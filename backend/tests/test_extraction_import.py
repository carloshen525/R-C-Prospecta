import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.database import Base
from app.models.lead import Lead
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.extraction_job import ExtractionJob
from app.services.lead_acquisition.lead_service import LeadAcquisitionService
from app.services.utils.campaign_association import add_campaign_lead_safe

@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    session = Session()
    yield session
    session.close()

def test_import_selected_leads_deduplication(db_session):
    # Cria campanha
    camp = Campaign(
        name="Campanha Teste",
        daily_limit=30,
        status="ativa"
    )
    db_session.add(camp)
    db_session.commit()
    db_session.refresh(camp)

    # Cria job com itens que contêm telefones repetidos
    # Item 0 e Item 1 compartilham o mesmo telefone (+5512981291053)
    items = [
        {
            "index": 0,
            "company_name": "Dr. Carlos Arantes",
            "phone": "+5512981291053",
            "city": "São José dos Campos",
            "state": "SP"
        },
        {
            "index": 1,
            "company_name": "Vale Odontologia",
            "phone": "+5512981291053",
            "city": "São José dos Campos",
            "state": "SP"
        },
        {
            "index": 2,
            "company_name": "Clínica Nova",
            "phone": "+5512999990000",
            "city": "São José dos Campos",
            "state": "SP"
        }
    ]

    job = ExtractionJob(
        segment="Dentista",
        city="São José dos Campos",
        state="SP",
        desired_qty=50,
        extracted_items=items,
        status="completed"
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    service = LeadAcquisitionService(db=db_session)
    res = service.import_selected_leads(
        job_id=job.id,
        selected_indices=[0, 1, 2],
        campaign_id=camp.id
    )

    assert res["imported_count"] == 3
    # Apenas 2 leads únicos criados porque 0 e 1 compartilham o telefone
    all_leads = db_session.query(Lead).all()
    assert len(all_leads) == 2

    # Apenas 2 vínculos de campanha criados
    all_cl = db_session.query(CampaignLead).filter(CampaignLead.campaign_id == camp.id).all()
    assert len(all_cl) == 2

    # Re-importar os mesmos não quebra e não duplica vínculo
    res2 = service.import_selected_leads(
        job_id=job.id,
        selected_indices=[0, 1, 2],
        campaign_id=camp.id
    )
    all_cl_after = db_session.query(CampaignLead).filter(CampaignLead.campaign_id == camp.id).all()
    assert len(all_cl_after) == 2


def test_add_campaign_lead_safe_ignores_duplicate_without_poisoning_session(db_session):
    camp = Campaign(name="Campanha Teste", daily_limit=30, status="ativa")
    lead = Lead(company_name="Clínica Duplicada", phone="+5512988887777", is_eligible=True)
    db_session.add_all([camp, lead])
    db_session.commit()

    assert add_campaign_lead_safe(db_session, campaign_id=camp.id, lead_id=lead.id) is True
    # Segunda chamada não deve lançar erro nem deixar a sessão inutilizável
    assert add_campaign_lead_safe(db_session, campaign_id=camp.id, lead_id=lead.id) is False

    db_session.commit()
    assert (
        db_session.query(CampaignLead)
        .filter(CampaignLead.campaign_id == camp.id, CampaignLead.lead_id == lead.id)
        .count()
        == 1
    )
