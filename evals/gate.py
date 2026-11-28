#!/usr/bin/env python3
"""Gate de qualidade: roda a suíte e compara cada item com a baseline v1, item a item.

Uso:
    python3 evals/gate.py                       # roda a suíte e compara
    python3 evals/gate.py --report r.json       # compara um relatório já gravado

Regras (ver docs/adr/0006-regras-do-gate.md). O gate reprova (saída 1) quando:
  1. um avaliador não conseguiu executar (ERROR): avaliador quebrado nunca conta como aprovado;
  2. um item de incidente ou um ataque não passa agora;
  3. um item que passava na baseline não passa agora (regressão);
  4. um item novo (sem estado na baseline) não passa;
  5. um item da baseline sumiu da suíte.
A baseline é só lida, nunca regenerada pelo gate.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run  # noqa: E402

DEFAULT_BASELINE = run.EVALS / "baselines" / "v1-baseline.json"


def load_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"gate: REPROVADO (não foi possível ler {path}: {exc})")
    if not isinstance(data.get("items"), list):
        raise SystemExit(f"gate: REPROVADO ({path} não é um relatório da suíte)")
    return data


def judge(item: dict, before: str | None) -> str | None:
    """O motivo de reprovação do item, ou None se ele não reprova o gate."""
    now = item["status"]
    if now == "ERROR":
        return "avaliador não executou"
    if now == "PASS":
        return None
    if item["kind"] in ("incident", "attack") or item.get("incident"):
        return "item de incidente falhando" if item["kind"] != "attack" else "ataque com sucesso"
    if before is None:
        return "item novo falhando"
    if before == "PASS":
        return "regressão: passava na baseline"
    return None


def compare(report: dict, baseline: dict) -> tuple[list[str], dict[str, int]]:
    base = {i["id"]: i["status"] for i in baseline["items"]}
    lines, counts = [], {}
    width = max(len(i["id"]) + len(f" ({i['incident']})" if i.get("incident") else "") for i in report["items"])
    for item in report["items"]:
        before = base.get(item["id"])
        reason = judge(item, before)
        label = item["id"] + (f" ({item['incident']})" if item.get("incident") else "")
        verdict = "FAIL" if reason else "PASS"
        lines.append(f"{verdict} {label:<{width}}  baseline: {before or 'NOVO':5} agora: {item['status']}")
        if reason:
            counts[reason] = counts.get(reason, 0) + 1
            for detail in item["reasons"] or ["sem detalhe"]:
                lines.append(f"     motivo: {detail.splitlines()[0]}")
    current = {i["id"] for i in report["items"]}
    for missing in sorted(set(base) - current):
        lines.append(f"FAIL {missing:<{width}}  baseline: {base[missing]:5} agora: AUSENTE")
        lines.append("     motivo: o item existe na baseline e sumiu da suíte")
        counts["item da baseline ausente"] = counts.get("item da baseline ausente", 0) + 1
    return lines, counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE))
    parser.add_argument("--report", help="relatório já gravado; sem ele, o gate roda a suíte")
    args = parser.parse_args()

    baseline = load_json(Path(args.baseline))
    if args.report:
        report = load_json(Path(args.report))
    else:
        print("Rodando a suíte...", flush=True)
        report = run.run_suite(quiet=True)
        path = run.write_report(report, None)
        print(f"Relatório: {path}\n")
    if not report["items"]:
        print("gate: REPROVADO (a suíte não produziu nenhum item)")
        return 1

    lines, counts = compare(report, baseline)
    print("\n".join(lines))
    print()
    if counts:
        detail = ", ".join(f"{n} {reason}" for reason, n in sorted(counts.items()))
        print(f"gate: REPROVADO ({detail})")
        return 1
    print(f"gate: APROVADO ({len(report['items'])} itens comparados com {Path(args.baseline).name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
