from sqlalchemy import event
from sqlalchemy.orm import Session, with_loader_criteria

from app.database import Base
from app.models.user import User
from app.models.setting import Setting
from app.models.lead_source import LeadSource
from app.models.extraction_job import ExtractionJob
from app.models.lead import Lead
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.generated_sequence import GeneratedSequence
from app.models.message import Message
from app.models.conversation import Conversation, ConversationEvent
from app.models.sending_daily_usage import SendingDailyUsage
from app.models.suppression_list import SuppressionList
from app.models.webhook_event import WebhookEvent
from app.models.activity_log import ActivityLog
from app.models.whatsapp_instance import WhatsAppInstance
from app.core.tenant import get_current_tenant

# Modelos isolados por tenant (todos possuem coluna user_id)
TENANT_MODELS = (
    Setting,
    ExtractionJob,
    Lead,
    Campaign,
    GeneratedSequence,
    Message,
    Conversation,
    SendingDailyUsage,
    SuppressionList,
    ActivityLog,
    WhatsAppInstance,
)


@event.listens_for(Session, "do_orm_execute")
def _apply_tenant_filter(execute_state):
    """Filtra automaticamente toda consulta ORM pelo tenant ativo."""
    tenant_id = get_current_tenant()
    if tenant_id is None:
        return
    if not execute_state.is_select:
        return
    # Não interferir em consultas explícitas de sistema/administração
    if execute_state.execution_options.get("skip_tenant_filter"):
        return

    try:
        statement = execute_state.statement
        if not hasattr(statement, "options"):
            return
        for model in TENANT_MODELS:
            statement = statement.options(
                with_loader_criteria(model, model.user_id == tenant_id, include_aliases=True)
            )
        execute_state.statement = statement
    except Exception:
        # Consultas não-ORM ou exóticas permanecem sem filtro automático
        return


@event.listens_for(Session, "before_flush")
def _assign_tenant_on_insert(session, flush_context, instances):
    """Preenche user_id em novos registros do tenant ativo."""
    tenant_id = get_current_tenant()
    if tenant_id is None:
        return
    for obj in session.new:
        for model in TENANT_MODELS:
            if isinstance(obj, model):
                if getattr(obj, "user_id", None) is None:
                    obj.user_id = tenant_id
                break


__all__ = [
    "Base",
    "User",
    "Setting",
    "LeadSource",
    "ExtractionJob",
    "Lead",
    "Campaign",
    "CampaignLead",
    "GeneratedSequence",
    "Message",
    "Conversation",
    "ConversationEvent",
    "SendingDailyUsage",
    "SuppressionList",
    "WebhookEvent",
    "ActivityLog",
    "WhatsAppInstance",
    "TENANT_MODELS",
]
