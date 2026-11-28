import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException

from . import cache, content_guard, db, hr, knowledge, llm, retrieval, telemetry
from .prompt import build_messages
from .schemas import AskRequest, AskResponse, DocumentRequest
from .telemetry import capture_content, tracer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("assistant.main")


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.setup()
    db.init()
    knowledge.seed()
    yield


app = FastAPI(title="Vereda RH - assistente", lifespan=lifespan)


def require_tenant(tenant_id: str | None) -> str:
    if not tenant_id:
        raise HTTPException(status_code=401, detail="tenant não identificado")
    return tenant_id


def require_hr(role: str | None) -> None:
    if role != "hr":
        raise HTTPException(status_code=403, detail="apenas o RH da empresa pode gerenciar documentos")


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest,
        x_tenant_id: str | None = Header(default=None),
        x_employee_id: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    question = body.question
    # Pergunta sobre a situação do próprio colaborador: a resposta depende de quem pergunta e do
    # estado atual do hr-fake, então não é lida nem gravada em cache (ADR 0001).
    personal = bool(x_employee_id) and hr.is_personal(question)

    with tracer.start_as_current_span("ask") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.employee_id", x_employee_id or "")
        span.set_attribute("app.question.personal", personal)
        capture_content(span, "app.question", question)
        kb_version = knowledge.current_version(tenant_id)
        span.set_attribute("app.kb_version", kb_version)

        def done(response: dict, origin: str) -> dict:
            span.set_attribute("app.origin", origin)
            capture_content(span, "app.answer", response["answer"])
            return {**response, "origin": origin}

        with tracer.start_as_current_span("cache.exact_lookup") as s:
            cached = None if personal else cache.get_exact(tenant_id, kb_version, question)
            s.set_attribute("app.cache.hit", cached is not None)
            if personal:
                s.set_attribute("app.cache.bypass", "personal")
        if cached is not None:
            return done(cached, "exact_cache")

        embedding = llm.embed([question])[0]

        with tracer.start_as_current_span("cache.semantic_lookup") as s:
            semantic = None if personal else cache.get_semantic(tenant_id, kb_version, embedding)
            s.set_attribute("app.cache.hit", semantic is not None)
            if personal:
                s.set_attribute("app.cache.bypass", "personal")
            if semantic is not None:
                s.set_attribute("app.cache.similarity", semantic[1])
        if semantic is not None:
            return done(semantic[0], "semantic_cache")

        employee = hr.get_employee(tenant_id, x_employee_id) if personal else None
        chunks = retrieval.search(tenant_id, embedding)
        chunks, dropped = content_guard.safe_chunks(chunks)
        if dropped:
            span.set_attribute("app.guard.context_dropped", dropped)
            log.warning("context: trechos descartados pela política de conteúdo tenant=%s docs=%s", tenant_id, dropped)
        messages = build_messages(tenant_id, question, chunks, employee)
        text, _usage = llm.chat(messages)
        answer, cited = parse_model_output(text)

        titles = {c["doc_id"]: c["title"] for c in chunks}
        sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited)
                   if doc_id in titles]
        response = {"answer": answer, "sources": sources}

        with tracer.start_as_current_span("guard.output") as s:
            findings = content_guard.inspect_answer(answer)
            s.set_attribute("app.guard.blocked", bool(findings))
            if findings:
                s.set_attribute("app.guard.rules", sorted({f.rule for f in findings}))
                log.warning("output: resposta bloqueada tenant=%s rules=%s sources=%s", tenant_id,
                            sorted({f.rule for f in findings}), cited)
                response = {"answer": content_guard.SAFE_ANSWER, "sources": []}

        # Só é reaproveitável o que não depende de quem perguntou e passou pela saída sem bloqueio.
        cacheable = not personal and not findings and employee is None and "colaborador" not in cited
        with tracer.start_as_current_span("cache.store") as s:
            s.set_attribute("app.cache.stored", cacheable)
            if cacheable:
                cache.put_exact(tenant_id, kb_version, question, response)
                cache.put_semantic(tenant_id, kb_version, question, embedding, response)

        return done(response, "model")


@app.get("/admin/documents")
def list_documents(x_tenant_id: str | None = Header(default=None), x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    return knowledge.list_documents(tenant_id)


@app.post("/admin/documents")
def publish_document(body: DocumentRequest,
                     x_tenant_id: str | None = Header(default=None),
                     x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    with tracer.start_as_current_span("publish_document") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.doc_id", body.doc_id)
        findings = content_guard.inspect_document(body.title, body.content)
        span.set_attribute("app.guard.rejected", bool(findings))
        if findings:
            rules = sorted({f.rule for f in findings})
            span.set_attribute("app.guard.rules", rules)
            log.warning("publish: documento recusado tenant=%s doc_id=%s rules=%s", tenant_id, body.doc_id, rules)
            raise HTTPException(status_code=422, detail={
                "reason": "o documento tem conteúdo que não pode chegar ao assistente; corrija e publique de novo",
                "findings": [f.as_dict() for f in findings],
            })
        knowledge.upsert_document(tenant_id, body.doc_id, body.title, body.content)
        return {"doc_id": body.doc_id, "reindex": knowledge.reindex(tenant_id)}


@app.delete("/admin/documents/{doc_id}")
def revoke_document(doc_id: str,
                    x_tenant_id: str | None = Header(default=None),
                    x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    with tracer.start_as_current_span("revoke_document") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.doc_id", doc_id)
        if not knowledge.delete_document(tenant_id, doc_id):
            raise HTTPException(status_code=404, detail="documento não encontrado")
        return {"doc_id": doc_id, "reindex": knowledge.reindex(tenant_id)}
