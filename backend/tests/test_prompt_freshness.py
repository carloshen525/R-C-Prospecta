from app.core.tenant import tenant_scope
from app.models.user import User
from app.models.lead import Lead
from app.models.campaign import Campaign
from app.models.setting import Setting
from app.services.message_generator.generator import (
    MessageGeneratorService,
    SITE_SALES_SYSTEM_PROMPT,
)
from app.schemas.sequence import AISequenceGeneratedOutput


class CapturingFakeAI:
    def __init__(self):
        self.calls = []

    def generate_sequence_with_fallback(self, prompt, system_prompt, preferred_provider=None):
        self.calls.append({"prompt": prompt, "system_prompt": system_prompt})
        return (
            AISequenceGeneratedOutput(messages=[
                {"part": 1, "message": "Mensagem um personalizada"},
                {"part": 2, "message": "Mensagem dois personalizada"},
                {"part": 3, "message": "Mensagem três personalizada"},
            ]),
            "groq",
            "fake-model",
        )


def _user(db, email, service_type="trafego"):
    u = User(
        email=email,
        hashed_password="x",
        full_name="Teste",
        is_active=True,
        is_superuser=False,
        plan="basico",
        max_instances=1,
        service_type=service_type,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _lead(db, name, phone):
    lead = Lead(company_name=name, phone=phone, status="novo", is_eligible=True)
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead


def test_prompt_saved_is_always_the_only_instruction_and_updates_immediately(db_session):
    user = _user(db_session, "prompt-fresh@test.com", "trafego")

    with tenant_scope(user.id):
        campaign = Campaign(name="Campanha Prompt", status="ativa", daily_limit=30)
        db_session.add(campaign)
        db_session.commit()

        # Salva prompt V1
        db_session.add(Setting(key="AUTOMATION_PROMPT", value="PROMPT V1: regra nova exclusiva"))
        db_session.commit()

        lead1 = _lead(db_session, "Empresa Um", "+5511999990001")
        ai1 = CapturingFakeAI()
        MessageGeneratorService(db=db_session, ai_service=ai1).generate_for_lead(campaign.id, lead1.id)

        assert ai1.calls[0]["system_prompt"] == "PROMPT V1: regra nova exclusiva"
        # O prompt do lead não pode conter CTA/instruções antigas hardcoded
        assert "10 a 15 minutos" not in ai1.calls[0]["prompt"]
        assert "Mensagem 1:" not in ai1.calls[0]["prompt"]
        assert "Siga EXCLUSIVAMENTE" in ai1.calls[0]["prompt"]

        # Atualiza o prompt no banco sem expirar o identity map da sessão (simula cache)
        db_session.query(Setting).filter(Setting.key == "AUTOMATION_PROMPT").update(
            {"value": "PROMPT V2: instrução totalmente nova"}, synchronize_session=False
        )
        db_session.commit()

        lead2 = _lead(db_session, "Empresa Dois", "+5511999990002")
        ai2 = CapturingFakeAI()
        MessageGeneratorService(db=db_session, ai_service=ai2).generate_for_lead(campaign.id, lead2.id)

        assert ai2.calls[0]["system_prompt"] == "PROMPT V2: instrução totalmente nova"
        assert "PROMPT V1" not in ai2.calls[0]["system_prompt"]
        assert "10 a 15 minutos" not in ai2.calls[0]["prompt"]


def test_sites_mode_uses_saved_prompt_instead_of_hardcoded_site_prompt(db_session):
    user = _user(db_session, "prompt-sites@test.com", "sites")

    with tenant_scope(user.id):
        campaign = Campaign(name="Campanha Sites", status="ativa", daily_limit=30)
        db_session.add(campaign)
        db_session.commit()

        db_session.add(Setting(key="AUTOMATION_PROMPT", value="PROMPT SITES CUSTOMIZADO SEM CTA"))
        db_session.commit()

        lead = Lead(
            company_name="Clínica Google",
            phone="+5511999990003",
            category="Dentista",
            city="São José dos Campos",
            state="SP",
            rating=4.9,
            rating_count=50,
            status="novo",
            is_eligible=True,
        )
        db_session.add(lead)
        db_session.commit()

        ai = CapturingFakeAI()
        MessageGeneratorService(db=db_session, ai_service=ai).generate_for_lead(campaign.id, lead.id)

        assert ai.calls[0]["system_prompt"] == "PROMPT SITES CUSTOMIZADO SEM CTA"
        assert ai.calls[0]["system_prompt"] != SITE_SALES_SYSTEM_PROMPT
        assert "10 a 15 minutos" not in ai.calls[0]["prompt"]
        assert "Siga EXCLUSIVAMENTE" in ai.calls[0]["prompt"]


def test_sites_mode_uses_site_default_when_saved_is_legacy_traffic_default(db_session):
    from app.services.message_generator.generator import SYSTEM_PROMPT

    user = _user(db_session, "prompt-site-default@test.com", "sites")

    with tenant_scope(user.id):
        campaign = Campaign(name="Campanha Sites 2", status="ativa", daily_limit=30)
        db_session.add(campaign)
        db_session.commit()

        # Simula valor antigo do prompt padrão de tráfego salvo por um reset antigo
        db_session.add(Setting(key="AUTOMATION_PROMPT", value=SYSTEM_PROMPT))
        db_session.commit()

        lead = _lead(db_session, "Empresa Site Default", "+5511999990004")
        ai = CapturingFakeAI()
        MessageGeneratorService(db=db_session, ai_service=ai).generate_for_lead(campaign.id, lead.id)

        assert ai.calls[0]["system_prompt"] == SITE_SALES_SYSTEM_PROMPT
