import pytest
from app.models.lead import Lead
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.extraction_job import ExtractionJob
from app.services.lead_acquisition.lead_service import LeadAcquisitionService
from app.schemas.extraction_file import EXTRACTION_FILE_FORMAT, EXTRACTION_FILE_VERSION


def build_file_payload(items):
    return {
        "format": EXTRACTION_FILE_FORMAT,
        "version": EXTRACTION_FILE_VERSION,
        "exported_at": "2026-11-28T14:00:00Z",
        "source": "google_scraper",
        "segment": "Dentista",
        "city": "São José dos Campos",
        "state": "SP",
        "country": "Brasil",
        "items": items,
    }


def test_import_from_file_creates_leads_and_campaign_links(db_session):
    camp = Campaign(name="Campanha Arquivo", daily_limit=30, status="ativa")
    db_session.add(camp)
    db_session.commit()

    payload = build_file_payload([
        {"company_name": "Dr. Carlos Arantes", "phone": "(12) 98129-1053", "raw_phone": "(12) 98129-1053"},
        {"company_name": "Vale Odontologia", "phone": "(12) 98129-1053", "raw_phone": "(12) 98129-1053"},
        {"company_name": "Clínica Nova", "phone": "(12) 99999-0000", "raw_phone": "(12) 99999-0000"},
    ])

    service = LeadAcquisitionService(db=db_session)
    result = service.import_from_file(payload, campaign_id=camp.id)

    assert result["imported_count"] == 3
    assert result["campaign_id"] == camp.id
    assert result["job_id"] is not None
    assert db_session.query(Lead).count() == 2
    assert db_session.query(CampaignLead).filter(CampaignLead.campaign_id == camp.id).count() == 2
    assert all(
        cl.status == "aguardando"
        for cl in db_session.query(CampaignLead).filter(CampaignLead.campaign_id == camp.id).all()
    )

    # Reimportar o mesmo arquivo não duplica leads nem vínculos
    result2 = service.import_from_file(payload, campaign_id=camp.id)
    assert result2["imported_count"] == 3
    assert db_session.query(Lead).count() == 2
    assert db_session.query(CampaignLead).filter(CampaignLead.campaign_id == camp.id).count() == 2


def test_import_from_file_rejects_unknown_format(db_session):
    service = LeadAcquisitionService(db=db_session)
    with pytest.raises(ValueError):
        service.import_from_file({"format": "outro.formato", "version": 1, "items": []})


def test_build_export_file_uses_known_format(db_session):
    job = ExtractionJob(
        segment="Dentista",
        city="São José dos Campos",
        state="SP",
        country="Brasil",
        desired_qty=1,
        source="google_scraper",
        status="completed",
        extracted_items=[
            {
                "index": 0,
                "company_name": "Dr. Carlos Arantes",
                "phone": "+5512981291053",
                "raw_phone": "(12) 98129-1053",
                "city": "São José dos Campos",
                "state": "SP",
                "is_imported": True,
                "lead_id": 10,
            }
        ],
    )
    db_session.add(job)
    db_session.commit()

    service = LeadAcquisitionService(db=db_session)
    payload = service.build_export_file(job.id)

    assert payload["format"] == EXTRACTION_FILE_FORMAT
    assert payload["version"] == EXTRACTION_FILE_VERSION
    assert payload["segment"] == "Dentista"
    assert payload["items"][0]["company_name"] == "Dr. Carlos Arantes"
    assert "is_imported" not in payload["items"][0]
