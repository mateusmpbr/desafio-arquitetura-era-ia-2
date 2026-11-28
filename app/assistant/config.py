import logging
import os

# Ambiente de execução. É a única configuração que decide o que a telemetria captura de conteúdo
# (ADR 0005): "production" não captura nada; "development" captura as mensagens enviadas ao modelo.
# Qualquer outro valor é tratado como production, o lado seguro.
_ENVIRONMENTS = {"production", "development"}
APP_ENV = os.environ.get("APP_ENV", "production").strip().lower()
if APP_ENV not in _ENVIRONMENTS:
    logging.getLogger("assistant.config").warning("APP_ENV=%r desconhecido; usando production", APP_ENV)
    APP_ENV = "production"
CAPTURE_CONTENT = APP_ENV == "development"

PROVIDER_BASE_URL = os.environ.get("PROVIDER_BASE_URL", "http://provider-fake:8090/openai/v1")
PROVIDER_API_KEY = os.environ.get("FAKE_OPENAI_KEY", "")
CHAT_MODEL = os.environ.get("CHAT_MODEL", "gpt-fake-large")
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "text-embedding-fake")
EMBEDDING_DIMENSIONS = int(os.environ.get("EMBEDDING_DIMENSIONS", "256"))

HR_BASE_URL = os.environ.get("HR_BASE_URL", "http://hr-fake:8091")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://vereda:vereda@postgres:5432/vereda")
KNOWLEDGE_BASE_DIR = os.environ.get("KNOWLEDGE_BASE_DIR", "/srv/knowledge_base")

SEMANTIC_CACHE_THRESHOLD = float(os.environ.get("SEMANTIC_CACHE_THRESHOLD", "0.92"))
RETRIEVAL_TOP_K = int(os.environ.get("RETRIEVAL_TOP_K", "4"))
CHUNK_MAX_CHARS = 1200

# Domínios de e-mail e de links que podem aparecer em documentos e respostas (canais oficiais).
# Vazio por padrão: nenhum documento atual traz contato externo (ADR 0004).
TRUSTED_CONTACT_DOMAINS = {d.strip().lower() for d in os.environ.get("TRUSTED_CONTACT_DOMAINS", "").split(",")
                           if d.strip()}

OTEL_SERVICE_NAME = os.environ.get("OTEL_SERVICE_NAME", "vereda-assistant")
OTEL_EXPORTER_OTLP_ENDPOINT = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4318")

TENANT_NAMES = {
    "estrela": "Padaria Estrela",
    "boreal": "Metalúrgica Boreal",
}
