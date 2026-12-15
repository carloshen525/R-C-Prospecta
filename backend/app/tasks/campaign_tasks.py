from app.celery_app import celery
from app.database import SessionLocal
from app.services.campaigns.engine import CampaignExecutionEngine
from app.models.message import Message
from app.core.tenant import tenant_scope
from app.core.logging import logger

@celery.task(name="app.tasks.campaign_tasks.dispatch_scheduled_campaign_messages")
def dispatch_scheduled_campaign_messages():
    """
    Tarefa periódica executada a cada 1 minuto pelo Celery Beat.
    O motor itera automaticamente por todos os usuários ativos (multi-tenant).
    """
    db = SessionLocal()
    try:
        engine = CampaignExecutionEngine(db=db)
        results = engine.dispatch_next_batch(max_messages=10)
        sent_count = sum(result.get("status") == "success" for result in results)
        if sent_count:
            logger.info(f"Fila enviou {sent_count} mensagem(ns) no ciclo atual.")
        elif results:
            logger.info(f"Ciclo sem envio confirmado: {results[0]}")
        return {"processed": sent_count, "details": results}
    except Exception as e:
        logger.error(f"Erro ao disparar mensagens agendadas: {e}")
        return {"error": str(e)}
    finally:
        db.close()

@celery.task(name="app.tasks.campaign_tasks.dispatch_single_message_now")
def dispatch_single_message_now(message_id: int):
    """Envia uma mensagem pontual sob demanda respeitando o tenant do registro."""
    db = SessionLocal()
    try:
        msg = db.query(Message).filter(Message.id == message_id).first()
        owner_id = msg.user_id if msg else None
        with tenant_scope(owner_id):
            engine = CampaignExecutionEngine(db=db)
            result = engine.send_single_message(message_id)
            return result
    finally:
        db.close()
