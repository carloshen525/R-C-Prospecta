"""Validações de URL para integrações."""
from urllib.parse import urlparse


def validate_evolution_url(value: str) -> str:
    """Valida e normaliza a URL base do servidor Evolution API.

    Rejeita valores que claramente não são URLs (ex.: e-mails preenchidos por
    autofill do navegador) e remove barra final / sufixo /manager.
    """
    v = (value or "").strip()
    if not v:
        return ""
    if any(ch.isspace() for ch in v):
        raise ValueError("URL inválida: remova os espaços da URL do servidor Evolution.")
    if "://" not in v:
        v = f"https://{v}"
    parsed = urlparse(v)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("URL inválida: utilize http:// ou https://.")
    if "@" in parsed.netloc:
        raise ValueError(
            "URL inválida: informe o endereço do servidor Evolution "
            "(ex.: https://sua-evolution.easypanel.host), não um e-mail."
        )
    if not parsed.hostname:
        raise ValueError("URL inválida: informe o endereço do servidor Evolution.")
    normalized = v.rstrip("/")
    if normalized.lower().endswith("/manager"):
        normalized = normalized[:-len("/manager")]
    return normalized
