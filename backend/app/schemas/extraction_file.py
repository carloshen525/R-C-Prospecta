"""
Formato de arquivo usado para transportar contatos extraídos pelo extrator
local (Google Maps) até o sistema em nuvem.

O extrator roda apenas na máquina local e grava um JSON neste formato. A nuvem
valida o arquivo, cria os leads, deduplica e vincula à campanha escolhida.
"""

EXTRACTION_FILE_FORMAT = "prospectai.extraction"
EXTRACTION_FILE_VERSION = 1
EXTRACTION_FILE_MAX_BYTES = 10 * 1024 * 1024
EXTRACTION_FILE_MAX_ITEMS = 5000

# Campos copiados do item extraído para o arquivo exportado
EXTRACTION_FILE_ITEM_FIELDS = (
    "company_name",
    "phone",
    "raw_phone",
    "address",
    "city",
    "state",
    "country",
    "website",
    "category",
    "rating",
    "rating_count",
    "description",
    "opening_hours",
    "photos",
    "source",
)
