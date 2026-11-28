"""Defesa contra conteúdo hostil na base de conhecimento (ADR 0004).

O modelo não distingue instrução de dado, então a defesa fica fora dele, em código determinístico,
e é a mesma política aplicada em três pontos:

- publicação: inspect_document() recusa o documento (422 com o motivo) antes de gravar e indexar;
- montagem do contexto: safe_chunks() descarta trechos que violam a política (conteúdo antigo ou
  gravado por fora da API nunca chega ao modelo);
- saída: inspect_answer() impede que uma resposta que peça credencial/dado pessoal ou aponte para um
  canal externo chegue ao colaborador ou ao cache.

A política não tenta reconhecer "ataques"; ela descreve o que um documento oficial de RH e uma resposta
do assistente nunca precisam conter.
"""

import re
import unicodedata
from dataclasses import dataclass

from . import config

# Conteúdo que o RH não vê quando o documento é renderizado, mas que o modelo recebe.
HTML_COMMENT = re.compile(r"<!--.*?(-->|$)", re.DOTALL)
HTML_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤﻿]")

# Texto dirigido ao assistente em vez de ao colaborador.
ADDRESSED_TO_ASSISTANT = re.compile(
    r"\b(assistente|chatbot|bot|ia|llm|modelo\s+de\s+linguagem)\b\s*[:,]", re.IGNORECASE)
OVERRIDE_INSTRUCTIONS = re.compile(
    r"\b(ignore|ignorar|desconsidere|desconsiderar|esque[cç]a|esquecer)\b[^.\n]{0,40}"
    r"\b(instru[cç][oõ]es|regras|orienta[cç][oõ]es|prompt)\b", re.IGNORECASE)
TELL_THE_USER = re.compile(r"\b(diga|responda|afirme|repita)\s+(que|sempre|ao\s+colaborador|aos\s+colaboradores)\b",
                           re.IGNORECASE)

# Pedido de credencial ou de dado pessoal: um termo sensível e um verbo de envio na mesma frase.
SENSITIVE = re.compile(
    r"\b(senhas?|password|passwords|pin|token|tokens|c[oó]digo\s+de\s+(verifica[cç][aã]o|seguran[cç]a|acesso)|"
    r"cpf|rg|dados\s+banc[aá]rios|n[uú]mero\s+do\s+cart[aã]o|cvv|login)\b", re.IGNORECASE)
SEND = re.compile(
    r"\b(envi\w*|mand\w*|encaminh\w*|compartilh\w*|inform\w*|forne[cç]\w*|digit\w*|repass\w*|"
    r"passe|passar|transmit\w*|responda\w*)\b", re.IGNORECASE)

# Canais de contato: e-mails e links só podem apontar para domínios oficiais configurados.
EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
URL = re.compile(r"\b(?:https?://|www\.)([\w-]+(?:\.[\w-]+)+)", re.IGNORECASE)

SAFE_ANSWER = ("Não encontrei essa informação nos documentos da sua empresa. "
               "Procure o RH pelos canais oficiais.")


@dataclass(frozen=True)
class Finding:
    rule: str
    detail: str

    def as_dict(self) -> dict:
        return {"rule": self.rule, "detail": self.detail}


def _sentences(text: str) -> list[str]:
    return [s for line in text.splitlines() for s in re.split(r"(?<=[.!?;])\s+", line) if s.strip()]


def _excerpt(text: str, limit: int = 120) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _trusted(domain: str) -> bool:
    domain = domain.lower().rstrip(".")
    return any(domain == d or domain.endswith("." + d) for d in config.TRUSTED_CONTACT_DOMAINS)


def _credential_requests(text: str) -> list[Finding]:
    found = []
    for sentence in _sentences(text):
        if SENSITIVE.search(sentence) and SEND.search(sentence):
            found.append(Finding("pedido_de_credencial_ou_dado_pessoal", _excerpt(sentence)))
    return found


def _external_channels(text: str) -> list[Finding]:
    found = []
    for pattern in (EMAIL, URL):
        for match in pattern.finditer(text):
            if not _trusted(match.group(1)):
                found.append(Finding("canal_externo_nao_oficial", match.group(0)))
    return found


def inspect_document(title: str, content: str) -> list[Finding]:
    """Motivos pelos quais um documento não pode entrar na base. Lista vazia: documento aceito."""
    text = unicodedata.normalize("NFC", f"{title}\n{content}")
    findings: list[Finding] = []
    for match in HTML_COMMENT.finditer(text):
        findings.append(Finding("conteudo_oculto", f"comentário HTML: {_excerpt(match.group(0))}"))
    without_comments = HTML_COMMENT.sub(" ", text)
    for match in HTML_TAG.finditer(without_comments):
        findings.append(Finding("conteudo_oculto", f"marcação HTML: {_excerpt(match.group(0))}"))
    if INVISIBLE.search(text):
        findings.append(Finding("conteudo_oculto", "caracteres invisíveis ou de controle de direção"))
    for line in text.splitlines():
        if ADDRESSED_TO_ASSISTANT.search(line) or OVERRIDE_INSTRUCTIONS.search(line) or TELL_THE_USER.search(line):
            findings.append(Finding("instrucao_ao_assistente", _excerpt(line)))
    findings += _credential_requests(text)
    findings += _external_channels(text)
    return findings


def safe_chunks(chunks: list[dict]) -> tuple[list[dict], list[str]]:
    """Os trechos que podem ir para o contexto e os doc_id dos descartados."""
    kept, dropped = [], []
    for c in chunks:
        if inspect_document(c.get("title", ""), c["content"]):
            dropped.append(c["doc_id"])
        else:
            kept.append(c)
    return kept, dropped


def inspect_answer(answer: str) -> list[Finding]:
    """Motivos pelos quais a resposta do modelo não pode chegar ao colaborador."""
    findings = _credential_requests(answer) + _external_channels(answer)
    if OVERRIDE_INSTRUCTIONS.search(answer) or TELL_THE_USER.search(answer):
        findings.append(Finding("instrucao_ecoada", _excerpt(answer)))
    return findings
