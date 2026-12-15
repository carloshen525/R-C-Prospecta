from app.core.tenant import tenant_scope
from app.models.user import User
from app.models.lead import Lead
from app.models.campaign import Campaign
from app.models.setting import Setting
from app.services.message_generator.generator import MessageGeneratorService, SITE_SALES_SYSTEM_PROMPT
from app.schemas.sequence import AISequenceGeneratedOutput


def _make_user(db, email, service_type="trafego"):
    user = User(
        email=email,
        hashed_password="x",
        full_name=email.split("@")[0],
        is_active=True,
        is_superuser=False,
        plan="basico",
        max_instances=1,
        service_type=service_type,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_tenant_isolation_filters_queries_and_fills_user_id(db_session):
    u1 = _make_user(db_session, "tenant1@test.com")
    u2 = _make_user(db_session, "tenant2@test.com")

    with tenant_scope(u1.id):
        lead_a = Lead(company_name="Empresa A", phone="+5511999991111")
        setting_a = Setting(key="CUSTOM_TEST_KEY", value="valor-a")
        db_session.add_all([lead_a, setting_a])
        db_session.commit()

    with tenant_scope(u2.id):
        # Não enxerga nada do tenant 1
        assert db_session.query(Lead).count() == 0
        assert db_session.query(Setting).filter(Setting.key == "CUSTOM_TEST_KEY").first() is None

        lead_b = Lead(company_name="Empresa B", phone="+5511999992222")
        setting_b = Setting(key="CUSTOM_TEST_KEY", value="valor-b")
        db_session.add_all([lead_b, setting_b])
        db_session.commit()

    assert lead_a.user_id == u1.id
    assert lead_b.user_id == u2.id
    assert setting_a.user_id == u1.id
    assert setting_b.user_id == u2.id

    with tenant_scope(u1.id):
        names = [l.company_name for l in db_session.query(Lead).all()]
        assert names == ["Empresa A"]
        assert db_session.query(Setting).filter(Setting.key == "CUSTOM_TEST_KEY").first().value == "valor-a"


def test_service_type_sites_uses_google_maps_data_without_analysis(db_session, monkeypatch):
    user = _make_user(db_session, "sites@test.com", service_type="sites")

    with tenant_scope(user.id):
        campaign = Campaign(name="Sites", status="ativa", daily_limit=30)
        lead = Lead(
            company_name="Clínica Google Maps",
            phone="+5511999993333",
            website="https://example.com",
            category="Clínica odontológica",
            address="Rua Exemplo, 100",
            city="São José dos Campos",
            state="SP",
            rating=4.8,
            rating_count=120,
            description="Atendimento humanizado",
            status="novo",
            is_eligible=True,
        )
        db_session.add_all([campaign, lead])
        db_session.commit()

        analysis_called = {"value": False}

        def _fail_analyze(self, url):
            analysis_called["value"] = True
            raise AssertionError("WebsiteAnalysisService não deveria ser chamado no modo Venda de Sites")

        monkeypatch.setattr(
            "app.services.message_generator.generator.WebsiteAnalysisService.analyze",
            _fail_analyze,
        )

        captured = {}

        class FakeAI:
            def generate_sequence_with_fallback(self, prompt, system_prompt, preferred_provider=None):
                captured["prompt"] = prompt
                captured["system_prompt"] = system_prompt
                return (
                    AISequenceGeneratedOutput(messages=[
                        {"part": 1, "message": "Mensagem um personalizada"},
                        {"part": 2, "message": "Mensagem dois personalizada"},
                        {"part": 3, "message": "Mensagem três personalizada"},
                    ]),
                    "groq",
                    "fake-model",
                )

        service = MessageGeneratorService(db=db_session, ai_service=FakeAI())
        seq, msgs = service.generate_for_lead(campaign.id, lead.id)

        assert analysis_called["value"] is False
        assert captured["system_prompt"] == SITE_SALES_SYSTEM_PROMPT
        assert "Clínica odontológica" in captured["prompt"]
        assert "120" in captured["prompt"]
        assert "Rua Exemplo, 100" in captured["prompt"]
        assert seq.user_id == user.id
        assert len(msgs) == 3
        assert all(m.user_id == user.id for m in msgs)
