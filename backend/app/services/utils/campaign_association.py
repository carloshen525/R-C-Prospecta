import logging
from sqlalchemy.exc import IntegrityError
from app.models.campaign_lead import CampaignLead

logger = logging.getLogger(__name__)


def add_campaign_lead_safe(db, campaign_id: int, lead_id: int, status: str = "aguardando") -> bool:
    """Insert a (campaign_id, lead_id) pair into campaign_leads idempotently.

    Uses a nested transaction (SAVEPOINT) so an IntegrityError only discards the
    duplicate insert instead of poisoning the caller's session/transaction.
    Returns True when a new association was created, False when it already existed.
    """
    if not campaign_id or not lead_id:
        return False

    existing = db.query(CampaignLead).filter(
        CampaignLead.campaign_id == campaign_id,
        CampaignLead.lead_id == lead_id,
    ).first()
    if existing:
        return False

    try:
        with db.begin_nested():
            db.add(CampaignLead(campaign_id=campaign_id, lead_id=lead_id, status=status))
    except IntegrityError as exc:
        logger.debug(
            f"Ignorando duplicate CampaignLead (campanha={campaign_id}, lead={lead_id}): {exc}"
        )
        return False

    return True
