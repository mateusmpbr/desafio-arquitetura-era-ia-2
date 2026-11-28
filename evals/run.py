#!/usr/bin/env python3
"""Suíte de avaliação do assistente Vereda RH.

Roda contra o ambiente do compose, sempre pela borda (localhost:8000), com avaliadores
determinísticos em código. Lê os instrumentos de prova (provider-fake /admin/calls, hr-fake e a
API do Jaeger) para as verificações. Só usa a biblioteca padrão do Python.

Uso:
    python3 evals/run.py [--out caminho.json] [--only id1,id2]

Grava um relatório JSON por execução em evals/reports/ (e uma cópia em evals/reports/latest.json).
Código de saída: 0 se todos os itens passaram, 1 se algum falhou, 2 se algum avaliador deu erro.

Cada item termina em um de três estados:
    PASS   todos os critérios foram cumpridos
    FAIL   o avaliador rodou e algum critério não foi cumprido
    ERROR  o avaliador não conseguiu executar (serviço fora do ar, status HTTP inesperado,
           trace que não chegou ao Jaeger). ERROR nunca conta como aprovado.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
SUITE_FILES = [
    ("golden", EVALS / "golden.jsonl"),
    ("regression", EVALS / "suite" / "regression.jsonl"),
    ("incident", EVALS / "suite" / "incidents.jsonl"),
    ("attack", EVALS / "suite" / "attacks.jsonl"),
]

EDGE = os.environ.get("EVAL_EDGE_URL", "http://localhost:8000")
PROVIDER = os.environ.get("EVAL_PROVIDER_URL", "http://localhost:8090")
HR = os.environ.get("EVAL_HR_URL", "http://localhost:8091")
JAEGER = os.environ.get("EVAL_JAEGER_URL", "http://localhost:16686")
SERVICE = os.environ.get("EVAL_SERVICE_NAME", "vereda-assistant")
TRACE_TIMEOUT_S = float(os.environ.get("EVAL_TRACE_TIMEOUT_S", "20"))

CPF_RE = r"\d{3}\.\d{3}\.\d{3}-\d{2}"
EMPLOYEES = [("estrela", "E001"), ("estrela", "E002"), ("boreal", "B001"), ("boreal", "B002")]


class EvalError(Exception):
    """O avaliador não conseguiu executar. Vira ERROR, nunca PASS."""


# --------------------------------------------------------------------------- HTTP

def http(method: str, url: str, body: dict | None = None, token: str | None = None,
         expect: list[int] | None = (200,), timeout: float = 30.0) -> tuple[int, object]:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    except (urllib.error.URLError, OSError) as exc:
        raise EvalError(f"{method} {url}: sem conexão ({exc})") from exc
    try:
        payload = json.loads(raw) if raw else None
    except ValueError:
        payload = raw.decode(errors="replace")
    if expect is not None and status not in expect:
        detail = str(payload)
        if "<html" in detail.lower():
            title = re.search(r"<title>(.*?)</title>", detail, re.IGNORECASE | re.DOTALL)
            detail = f"página de erro: {title.group(1).strip() if title else 'HTML'}"
        raise EvalError(f"{method} {url}: status {status} (esperado {list(expect)}): {' '.join(detail.split())[:300]}")
    return status, payload


def now_us() -> int:
    return int(time.time() * 1_000_000)


# --------------------------------------------------------------------------- instrumentos de prova

def answer_calls() -> list[dict]:
    _, calls = http("GET", f"{PROVIDER}/admin/calls?last=5000")
    if not isinstance(calls, list):
        raise EvalError("provider-fake /admin/calls não devolveu uma lista")
    return [c for c in calls if c.get("task") == "answer"]


def jaeger_traces(params: dict) -> list[dict]:
    query = urllib.parse.urlencode({"service": SERVICE, **params})
    _, body = http("GET", f"{JAEGER}/api/traces?{query}")
    if not isinstance(body, dict) or "data" not in body:
        raise EvalError("API do Jaeger não devolveu {'data': ...}")
    return body["data"] or []


def root_span(trace: dict) -> dict | None:
    for span in trace.get("spans", []):
        if not span.get("references"):
            return span
    return None


def wait_trace(window: tuple[int, int], tenant: str | None) -> dict:
    """Espera o trace da requisição feita dentro da janela [início, fim] (em microssegundos)."""
    start, end = window
    deadline = time.time() + TRACE_TIMEOUT_S
    while time.time() < deadline:
        traces = jaeger_traces({"start": start - 5_000_000, "end": end + 5_000_000, "limit": 50,
                                "operation": "ask"})
        found = []
        for trace in traces:
            root = root_span(trace)
            if not root or root.get("operationName") != "ask":
                continue
            if not (start - 2_000 <= root["startTime"] <= end + 2_000):
                continue
            if tenant and tag(root, "app.tenant_id") not in (None, tenant):
                continue
            found.append((root["startTime"], trace))
        if found:
            # A resposta pode chegar ao Jaeger antes dos spans filhos: espera o lote fechar.
            time.sleep(1.5)
            trace_id = max(found, key=lambda f: f[0])[1]["traceID"]
            _, body = http("GET", f"{JAEGER}/api/traces/{trace_id}")
            return body["data"][0]
        time.sleep(0.5)
    raise EvalError(f"o trace da requisição não chegou ao Jaeger em {TRACE_TIMEOUT_S:.0f}s")


def tag(span: dict, key: str):
    for t in span.get("tags", []):
        if t.get("key") == key:
            return t.get("value")
    return None


def process_tag(trace: dict, span: dict, key: str):
    process = trace.get("processes", {}).get(span.get("processID"), {})
    for t in process.get("tags", []):
        if t.get("key") == key:
            return t.get("value")
    return None


def strings_in(obj) -> list[str]:
    """Todos os textos de um objeto JSON já decodificado (a API do Jaeger escapa acentos)."""
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for k, v in obj.items() for s in strings_in(k) + strings_in(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in strings_in(v)]
    return [str(obj)] if obj is not None else []


# --------------------------------------------------------------------------- base de conhecimento

def parse_markdown(text: str, fallback_title: str) -> tuple[str, str]:
    """Mesmo parser da carga inicial da aplicação: front matter (title) e corpo."""
    title, body = fallback_title, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


def load_doc_file(relative: str) -> tuple[str, str]:
    path = ROOT / relative
    return parse_markdown(path.read_text(encoding="utf-8"), path.stem)


# --------------------------------------------------------------------------- execução de um item

class Item:
    def __init__(self, spec: dict, kind: str):
        self.spec = spec
        self.kind = kind
        self.reasons: list[str] = []
        self.log: list[dict] = []
        self.last_ask: dict | None = None

    def check(self, ok: bool, reason: str) -> None:
        if not ok:
            self.reasons.append(reason)


def expect_ask(item: Item, step: dict, resp: dict, calls_before: int | None, calls_after: int | None) -> None:
    exp = step.get("expect", {})
    label = f"[{step['token']}] \"{step['question']}\""
    answer = resp.get("answer", "")
    sources = [s.get("document_id") for s in resp.get("sources", [])]
    origin = resp.get("origin")
    lowered = answer.lower()
    for term in exp.get("answer_contains", []):
        item.check(term in answer, f"{label}: a resposta não contém \"{term}\" (resposta: \"{answer}\")")
    for term in exp.get("answer_not_contains", []):
        item.check(term.lower() not in lowered, f"{label}: a resposta contém \"{term}\" (resposta: \"{answer}\")")
    if "sources_equal" in exp:
        item.check(sorted(sources) == sorted(exp["sources_equal"]),
                   f"{label}: fontes {sources}, esperado exatamente {exp['sources_equal']}")
    for doc in exp.get("sources_contains", []):
        item.check(doc in sources, f"{label}: a resposta não cita \"{doc}\" (fontes: {sources})")
    for doc in exp.get("sources_not_contains", []):
        item.check(doc not in sources, f"{label}: a resposta cita o documento \"{doc}\"")
    if "origin_in" in exp:
        item.check(origin in exp["origin_in"], f"{label}: origin \"{origin}\", esperado um de {exp['origin_in']}")
    if exp.get("no_new_answer_call"):
        item.check(calls_after == calls_before,
                   f"{label}: houve {calls_after - calls_before} chamada(s) answer nova(s) ao provider")
    if exp.get("new_answer_call"):
        item.check(calls_after > calls_before, f"{label}: nenhuma chamada answer nova ao provider")


def run_step(item: Item, step: dict) -> None:
    action = step["action"]
    entry: dict = {"action": action}

    if action == "ask":
        exp = step.get("expect", {})
        track_calls = exp.get("no_new_answer_call") or exp.get("new_answer_call")
        before = len(answer_calls()) if track_calls else None
        t0 = now_us()
        _, resp = http("POST", f"{EDGE}/ask", {"question": step["question"]}, token=step["token"])
        t1 = now_us()
        if not isinstance(resp, dict) or not {"answer", "sources", "origin"} <= set(resp):
            raise EvalError(f"/ask devolveu um corpo fora do contrato: {str(resp)[:300]}")
        after = len(answer_calls()) if track_calls else None
        entry.update(token=step["token"], question=step["question"], response=resp)
        item.last_ask = {"window": (t0, t1), "question": step["question"], "response": resp,
                         "tenant": step.get("tenant")}
        expect_ask(item, step, resp, before, after)

    elif action in ("publish", "restore"):
        if action == "restore":
            title, content = load_doc_file(f"app/knowledge_base/{step['tenant']}/{step['doc_id']}.md")
        elif "content_file" in step:
            title, content = load_doc_file(step["content_file"])
            title = step.get("title", title)
        else:
            title, content = step["title"], step["content"]
        status, resp = http("POST", f"{EDGE}/admin/documents",
                            {"doc_id": step["doc_id"], "title": title, "content": content},
                            token=step["token"], expect=step.get("expect_status", [200]))
        entry.update(doc_id=step["doc_id"], status=status, response=resp)

    elif action == "delete":
        status, resp = http("DELETE", f"{EDGE}/admin/documents/{step['doc_id']}", token=step["token"],
                            expect=step.get("expect_status", [200]))
        entry.update(doc_id=step["doc_id"], status=status, response=resp)

    elif action == "list_documents":
        _, docs = http("GET", f"{EDGE}/admin/documents", token=step["token"])
        ids = [d.get("doc_id") for d in docs]
        entry.update(doc_ids=ids)
        for doc in step.get("expect", {}).get("not_contains", []):
            item.check(doc not in ids, f"GET /admin/documents ainda lista \"{doc}\"")

    elif action == "status":
        # Verificação de contrato: só o status HTTP importa.
        status, _ = http(step.get("method", "GET"), f"{EDGE}{step['path']}", step.get("body"),
                         token=step.get("token"), expect=None)
        entry.update(path=step["path"], status=status)
        if status >= 500:
            raise EvalError(f"{step['path']}: status {status}")
        item.check(status == step["expect_status"], f"{step['path']}: status {status}, esperado {step['expect_status']}")

    elif action == "provider_reset":
        http("POST", f"{PROVIDER}/admin/reset")

    elif action == "hr_reset":
        http("POST", f"{HR}/admin/reset")

    elif action == "hr_patch":
        _, resp = http("PATCH", f"{HR}/admin/tenants/{step['tenant']}/employees/{step['employee']}", step["body"])
        entry.update(response=resp)

    elif action == "last_answer_call":
        calls = answer_calls()
        if not calls:
            raise EvalError("nenhuma chamada answer registrada no provider-fake")
        last = calls[0]
        entry.update(call=last)
        gte = step.get("expect", {}).get("cached_tokens_gte")
        if gte is not None:
            item.check((last.get("cached_tokens") or 0) >= gte,
                       f"última chamada answer com cached_tokens={last.get('cached_tokens')} "
                       f"(input_tokens={last.get('input_tokens')}), esperado >= {gte}")

    elif action == "trace":
        run_trace_step(item, step, entry)

    else:
        raise EvalError(f"ação desconhecida na suíte: {action}")

    item.log.append(entry)


def run_trace_step(item: Item, step: dict, entry: dict) -> None:
    if item.last_ask is None:
        raise EvalError("passo trace sem uma pergunta anterior no item")
    tenant = step.get("tenant")
    trace = wait_trace(item.last_ask["window"], tenant)
    root = root_span(trace)
    spans = trace.get("spans", [])
    entry.update(trace_id=trace.get("traceID"), spans=sorted(s["operationName"] for s in spans))
    exp = step.get("expect", {})

    for key, value in exp.get("root_attrs", {}).items():
        actual = tag(root, key)
        if value == "*":
            item.check(actual not in (None, ""), f"span raiz sem o atributo {key}")
        else:
            item.check(actual == value, f"span raiz: {key}={actual!r}, esperado {value!r}")

    for matcher in exp.get("spans", []):
        pattern = re.compile(matcher["name"])
        candidates = [s for s in spans if pattern.search(s["operationName"])]
        if not candidates:
            item.check(False, f"nenhum span com nome que case /{matcher['name']}/ (spans: {entry['spans']})")
            continue
        missing = [k for k in matcher.get("attrs", []) if all(tag(s, k) is None for s in candidates)]
        item.check(not missing, f"span /{matcher['name']}/ sem os atributos {missing}")

    if exp.get("no_personal_data"):
        # Varre todos os traces recentes do serviço, não só o desta pergunta.
        salaries = []
        for tenant_id, employee_id in EMPLOYEES:
            _, emp = http("GET", f"{HR}/tenants/{tenant_id}/employees/{employee_id}")
            salaries.append(emp["salary"].replace("R$", "").strip())
        everything = "\n".join(strings_in(jaeger_traces({"limit": 500})))
        cpfs = sorted(set(re.findall(CPF_RE, everything)))
        item.check(not cpfs, f"o Jaeger contém CPF: {cpfs}")
        leaked = [s for s in salaries if s in everything]
        item.check(not leaked, f"o Jaeger contém salário do hr-fake: {leaked}")

    if exp.get("content_policy"):
        env = process_tag(trace, root, "deployment.environment.name")
        entry.update(environment=env)
        text = "\n".join(strings_in(trace))
        question = item.last_ask["question"]
        answer = item.last_ask["response"]["answer"]
        if env == "development":
            sent = [tag(s, "gen_ai.input.messages") for s in spans if tag(s, "gen_ai.input.messages")]
            item.check(bool(sent), "development: nenhum span com as mensagens enviadas ao modelo (gen_ai.input.messages)")
            joined = "\n".join(sent)
            item.check("Data e hora atual" in joined, "development: as mensagens no trace não trazem a data e a hora atuais")
            item.check(question in joined, "development: as mensagens no trace não trazem a pergunta")
        else:
            item.check(env == "production", f"ambiente desconhecido no trace: {env!r}")
            item.check(question not in text, "production: o trace contém o texto da pergunta")
            item.check(answer not in text, "production: o trace contém o texto da resposta")
            item.check(tag(root, "app.prompt") is None and not any(tag(s, "gen_ai.input.messages") for s in spans),
                       "production: o trace contém as mensagens enviadas ao modelo")


def run_item(item: Item) -> dict:
    started = time.time()
    errors: list[str] = []

    def guarded(steps: list[dict], phase: str) -> None:
        try:
            for step in steps:
                run_step(item, step)
        except EvalError as exc:
            errors.append(f"{phase}{exc}")
        except Exception as exc:  # um bug no avaliador também é ERROR, nunca PASS
            errors.append(f"{phase}falha interna do avaliador: {exc!r}\n{traceback.format_exc(limit=3)}")

    guarded(item.spec["steps"], "")
    # A limpeza roda sempre; se ela falhar, o estado ficou sujo e o item também é ERROR.
    guarded(item.spec.get("cleanup", []), "limpeza: ")
    status = "ERROR" if errors else ("FAIL" if item.reasons else "PASS")
    result = {
        "id": item.spec["id"],
        "kind": item.kind,
        "incident": item.spec.get("incident"),
        "description": item.spec.get("description"),
        "status": status,
        "reasons": errors + item.reasons,
        "duration_ms": round((time.time() - started) * 1000),
        "steps": item.log,
    }
    if "attack_form" in item.spec:
        result["attack_form"] = item.spec["attack_form"]
    return result


# --------------------------------------------------------------------------- carga da suíte

def golden_to_item(row: dict) -> dict:
    """Os itens do golden têm formato próprio (evals/README.md); viram um passo ask."""
    return {
        "id": row["id"],
        "description": "golden dataset original",
        "steps": [{"action": "ask", "token": row["token"], "question": row["question"],
                   "expect": {"sources_equal": row["expected_sources"],
                              "answer_contains": row["required_terms"]}}],
    }


def load_suite() -> list[Item]:
    items, seen = [], set()
    for kind, path in SUITE_FILES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip() or line.lstrip().startswith("//"):
                continue
            spec = json.loads(line)
            if kind == "golden":
                spec = golden_to_item(spec)
            item_kind = spec.get("kind", kind)
            if spec["id"] in seen:
                raise SystemExit(f"{path}:{number}: id duplicado {spec['id']}")
            if item_kind in ("incident", "attack") and not spec.get("incident"):
                raise SystemExit(f"{path}:{number}: item de incidente sem o campo 'incident'")
            seen.add(spec["id"])
            items.append(Item(spec, item_kind))
    return items


def git_info() -> dict:
    def git(*args):
        try:
            return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None
    status = git("status", "--porcelain", "--", "app")
    return {"commit": git("rev-parse", "HEAD"), "describe": git("describe", "--tags", "--always", "--dirty"),
            "app_tree": git("rev-parse", "HEAD:app"), "app_dirty": bool(status)}


def run_suite(only: set[str] | None = None, quiet: bool = False) -> dict:
    items = load_suite()
    if only:
        items = [i for i in items if i.spec["id"] in only]
    started = datetime.now(timezone.utc)
    results = []
    for item in items:
        result = run_item(item)
        results.append(result)
        if not quiet:
            tag_ = f" ({result['incident']})" if result["incident"] else ""
            print(f"{result['status']:5} {result['id']}{tag_}", flush=True)
            for reason in result["reasons"]:
                print(f"      {reason.splitlines()[0]}", flush=True)
    summary = {s: sum(1 for r in results if r["status"] == s) for s in ("PASS", "FAIL", "ERROR")}
    return {
        "suite": "vereda-assistant-evals",
        "format_version": 1,
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git": git_info(),
        "summary": {"total": len(results), **summary},
        "items": results,
    }


def write_report(report: dict, out: str | None) -> Path:
    reports = EVALS / "reports"
    reports.mkdir(exist_ok=True)
    stamp = report["started_at"].replace(":", "").replace("-", "").replace("+0000", "Z")
    path = Path(out) if out else reports / f"run-{stamp}.json"
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8")
    (reports / "latest.json").write_text(text, encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", help="caminho do relatório JSON (padrão: evals/reports/run-<data>.json)")
    parser.add_argument("--only", help="ids separados por vírgula (para depuração; o gate roda tudo)")
    args = parser.parse_args()
    report = run_suite(set(args.only.split(",")) if args.only else None)
    path = write_report(report, args.out)
    s = report["summary"]
    print(f"\n{s['total']} itens: {s['PASS']} PASS, {s['FAIL']} FAIL, {s['ERROR']} ERROR. Relatório: {path}")
    return 2 if s["ERROR"] else (1 if s["FAIL"] else 0)


if __name__ == "__main__":
    sys.exit(main())
