from datetime import datetime, timedelta

from app.services.campaigns.engine import CampaignExecutionEngine
from app.models.lead import Lead
from app.models.campaign import Campaign
from app.models.message import Message


class FakeEvolutionClient:
    def __init__(self):
        self.sent = []

    def send_text_message(self, phone: str, text: str):
        self.sent.append((phone, text))
        return {"key": {"id": f"EVO_{len(self.sent)}"}}


def _create_base(db_session):
    campaign = Campaign(name="Campanha Sequência", status="ativa", daily_limit=30)
    lead = Lead(
        company_name="Clínica Sequência",
        phone="+5516999990000",
        status="mensagens_geradas",
        is_eligible=True,
    )
    db_session.add_all([campaign, lead])
    db_session.commit()
    return campaign, lead


def _add_message(db_session, campaign, lead, part, status="pendente", error_message=None):
    scheduled = datetime.utcnow() - timedelta(minutes=1)
    msg = Message(
        campaign_id=campaign.id,
        lead_id=lead.id,
        part_number=part,
        original_content=f"mensagem {part}",
        final_content=f"mensagem {part}",
        status=status,
        scheduled_for=scheduled,
        error_message=error_message,
    )
    db_session.add(msg)
    db_session.commit()
    return msg


def test_send_lead_sequence_sends_all_three_parts(db_session, monkeypatch):
    monkeypatch.setattr("app.services.campaigns.engine.is_within_sending_window", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr("time.sleep", lambda *_: None)

    campaign, lead = _create_base(db_session)
    msgs = [_add_message(db_session, campaign, lead, part) for part in (1, 2, 3)]

    evolution = FakeEvolutionClient()
    engine = CampaignExecutionEngine(db_session, evolution_client=evolution)
    results = engine.send_lead_sequence(lead.id, campaign.id)

    assert len(evolution.sent) == 3
    assert len(results) == 3
    for msg in msgs:
        db_session.refresh(msg)
        assert msg.status == "enviado"
    db_session.refresh(lead)
    assert lead.status == "contatado"
    assert lead.is_eligible is False


def test_process_waiting_queue_sends_lead_with_generated_messages(db_session, monkeypatch):
    monkeypatch.setattr("app.services.campaigns.engine.is_within_sending_window", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr("time.sleep", lambda *_: None)

    campaign, lead = _create_base(db_session)
    msgs = [_add_message(db_session, campaign, lead, part) for part in (1, 2, 3)]

    evolution = FakeEvolutionClient()
    engine = CampaignExecutionEngine(db_session, evolution_client=evolution)
    result = engine.process_waiting_queue(max_leads=5, apply_min_interval=False)

    assert result["processed"] == 1
    assert len(evolution.sent) == 3
    for msg in msgs:
        db_session.refresh(msg)
        assert msg.status == "enviado"
    db_session.refresh(lead)
    assert lead.status == "contatado"


def test_process_waiting_queue_handles_generation_failure(db_session, monkeypatch):
    monkeypatch.setattr("app.services.campaigns.engine.is_within_sending_window", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(
        "app.services.message_generator.generator.MessageGeneratorService.generate_for_lead",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("falha de IA")),
    )

    campaign, lead = _create_base(db_session)
    lead.status = "novo"
    db_session.commit()

    evolution = FakeEvolutionClient()
    engine = CampaignExecutionEngine(db_session, evolution_client=evolution)
    result = engine.process_waiting_queue(max_leads=5, apply_min_interval=False, use_cycle_lock=False)

    assert result["processed"] == 0
    assert result["errors"]
    assert len(evolution.sent) == 0
    db_session.refresh(lead)
    assert lead.status == "erro"


def test_process_waiting_queue_reactivates_paused_system_campaign(db_session, monkeypatch):
    monkeypatch.setattr("app.services.campaigns.engine.is_within_sending_window", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr("time.sleep", lambda *_: None)

    campaign, lead = _create_base(db_session)
    campaign.status = "pausada"
    db_session.commit()
    msgs = [_add_message(db_session, campaign, lead, part) for part in (1, 2, 3)]

    evolution = FakeEvolutionClient()
    engine = CampaignExecutionEngine(db_session, evolution_client=evolution)
    result = engine.process_waiting_queue(max_leads=5, apply_min_interval=False, use_cycle_lock=False)

    assert result["processed"] == 1
    assert len(evolution.sent) == 3
    db_session.refresh(campaign)
    assert campaign.status == "ativa"


def test_process_waiting_queue_revives_cancelled_messages(db_session, monkeypatch):
    monkeypatch.setattr("app.services.campaigns.engine.is_within_sending_window", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr("time.sleep", lambda *_: None)

    campaign, lead = _create_base(db_session)
    msgs = [
        _add_message(db_session, campaign, lead, part, status="cancelado", error_message="cancelada antiga")
        for part in (1, 2, 3)
    ]

    evolution = FakeEvolutionClient()
    engine = CampaignExecutionEngine(db_session, evolution_client=evolution)
    result = engine.process_waiting_queue(max_leads=5, apply_min_interval=False, use_cycle_lock=False)

    assert result["processed"] == 1
    assert len(evolution.sent) == 3
    for msg in msgs:
        db_session.refresh(msg)
        assert msg.status == "enviado"


def test_process_waiting_queue_revives_failed_predecessor_with_later_part_pending(db_session, monkeypatch):
    monkeypatch.setattr("app.services.campaigns.engine.is_within_sending_window", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr("time.sleep", lambda *_: None)

    campaign, lead = _create_base(db_session)
    msg1 = _add_message(db_session, campaign, lead, 1, status="enviado")
    msg1.sent_at = datetime.utcnow()
    msg2 = _add_message(db_session, campaign, lead, 2, status="falhou", error_message="falha temporária")
    msg3 = _add_message(db_session, campaign, lead, 3, status="pendente")
    db_session.commit()

    evolution = FakeEvolutionClient()
    engine = CampaignExecutionEngine(db_session, evolution_client=evolution)
    result = engine.process_waiting_queue(max_leads=5, apply_min_interval=False, use_cycle_lock=False)

    assert result["processed"] == 1
    assert len(evolution.sent) == 2
    for msg in (msg1, msg2, msg3):
        db_session.refresh(msg)
    assert msg1.status == "enviado"
    assert msg2.status == "enviado"
    assert msg3.status == "enviado"


def test_process_waiting_queue_moves_past_orphaned_followup(db_session, monkeypatch):
    monkeypatch.setattr("app.services.campaigns.engine.is_within_sending_window", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr("time.sleep", lambda *_: None)

    campaign, orphaned_lead = _create_base(db_session)
    first_part = _add_message(db_session, campaign, orphaned_lead, 1, status="enviado")
    first_part.sent_at = datetime.utcnow()
    orphaned_followup = _add_message(db_session, campaign, orphaned_lead, 3, status="pendente")

    next_lead = Lead(
        company_name="Clínica seguinte",
        phone="+5516999990001",
        status="mensagens_geradas",
        is_eligible=True,
    )
    db_session.add(next_lead)
    db_session.commit()
    next_messages = [_add_message(db_session, campaign, next_lead, part) for part in (1, 2, 3)]

    evolution = FakeEvolutionClient()
    engine = CampaignExecutionEngine(db_session, evolution_client=evolution)
    result = engine.process_waiting_queue(
        max_leads=5,
        apply_min_interval=False,
        use_cycle_lock=False,
        stop_after_first_success=True,
    )

    assert result["processed"] == 1
    assert len(evolution.sent) == 3
    db_session.refresh(orphaned_followup)
    assert orphaned_followup.status == "pendente"
    for msg in next_messages:
        db_session.refresh(msg)
        assert msg.status == "enviado"


def test_process_waiting_queue_ignores_paused_automation(db_session, monkeypatch):
    from app.models.setting import Setting

    monkeypatch.setattr("app.services.campaigns.engine.is_within_sending_window", lambda *a, **k: (True, "ok"))
    db_session.add(Setting(key="AUTOMATION_STATUS", value="pausada"))
    db_session.commit()

    campaign, lead = _create_base(db_session)
    _add_message(db_session, campaign, lead, 1)

    evolution = FakeEvolutionClient()
    engine = CampaignExecutionEngine(db_session, evolution_client=evolution)
    result = engine.process_waiting_queue(max_leads=5, apply_min_interval=False)

    assert result["processed"] == 0
    assert result["reason"] == "automação pausada"
    assert len(evolution.sent) == 0


def test_requeue_legacy_cancelled_followups_and_send_them(db_session, monkeypatch):
    monkeypatch.setattr("app.services.campaigns.engine.is_within_sending_window", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr("time.sleep", lambda *_: None)

    campaign, lead = _create_base(db_session)
    lead.status = "contatado"
    db_session.commit()

    bug_error = "Envio cancelado pois o lead está em status 'contatado'"
    msg1 = _add_message(db_session, campaign, lead, 1, status="enviado")
    msg1.sent_at = datetime.utcnow()
    msg2 = _add_message(db_session, campaign, lead, 2, status="cancelado", error_message=bug_error)
    msg3 = _add_message(db_session, campaign, lead, 3, status="cancelado", error_message=bug_error)
    db_session.commit()

    evolution = FakeEvolutionClient()
    engine = CampaignExecutionEngine(db_session, evolution_client=evolution)

    requeued = engine.requeue_legacy_cancelled_followups()
    assert requeued == 2
    db_session.refresh(msg2)
    db_session.refresh(msg3)
    db_session.refresh(lead)
    assert msg2.status == "pendente"
    assert msg3.status == "pendente"
    assert lead.status == "mensagens_geradas"

    results = engine.send_lead_sequence(lead.id, campaign.id)

    assert len(evolution.sent) == 2
    assert len(results) == 2
    db_session.refresh(msg2)
    db_session.refresh(msg3)
    db_session.refresh(lead)
    assert msg2.status == "enviado"
    assert msg3.status == "enviado"
    assert lead.status == "contatado"
    assert lead.is_eligible is False
