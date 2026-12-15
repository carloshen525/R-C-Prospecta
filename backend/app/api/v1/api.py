from fastapi import APIRouter, Depends
from app.api.v1.endpoints import (
    auth,
    dashboard,
    extraction,
    leads,
    campaigns,
    automation,
    ai_settings,
    evolution,
    conversations,
    reports,
    settings,
    admin,
    instances,
)
from app.api.v1.endpoints.auth import get_current_user
from app.api.v1.webhooks import evolution_webhook

api_router = APIRouter()

protected = [Depends(get_current_user)]

api_router.include_router(auth.router, prefix="/auth", tags=["Autenticação"])
api_router.include_router(dashboard.router, prefix="/dashboard", tags=["Dashboard"], dependencies=protected)
api_router.include_router(extraction.router, prefix="/extraction", tags=["Extrator de Leads"], dependencies=protected)
api_router.include_router(leads.router, prefix="/leads", tags=["Leads"], dependencies=protected)
api_router.include_router(automation.router, prefix="/automation", tags=["Automação de Prospecção"], dependencies=protected)
api_router.include_router(campaigns.router, prefix="/campaigns", tags=["Campanhas"], dependencies=protected)
api_router.include_router(ai_settings.router, prefix="/ai", tags=["Inteligência Artificial"], dependencies=protected)
api_router.include_router(evolution.router, prefix="/evolution", tags=["Evolution WhatsApp API"], dependencies=protected)
api_router.include_router(conversations.router, prefix="/conversations", tags=["Conversas e Atendimento"], dependencies=protected)
api_router.include_router(reports.router, prefix="/reports", tags=["Relatórios"], dependencies=protected)
api_router.include_router(settings.router, prefix="/settings", tags=["Configurações"], dependencies=protected)
api_router.include_router(instances.router, prefix="/instances", tags=["Instâncias WhatsApp"], dependencies=protected)
api_router.include_router(admin.router, prefix="/admin", tags=["Administração"])
api_router.include_router(evolution_webhook.router, prefix="/webhooks/evolution", tags=["Webhooks"])
