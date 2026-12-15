import json
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, File, Form, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from typing import List, Optional
from app.config import settings
from app.database import get_db
from app.models.extraction_job import ExtractionJob
from app.schemas.extraction import ExtractionJobCreate, ExtractionJobResponse, ExtractionImportRequest
from app.schemas.extraction_file import (
    EXTRACTION_FILE_FORMAT,
    EXTRACTION_FILE_VERSION,
    EXTRACTION_FILE_MAX_BYTES,
)
from app.services.lead_acquisition.lead_service import LeadAcquisitionService
from app.core.logging import logger

router = APIRouter()

def execute_job_in_background(job_id: int):
    from app.database import SessionLocal
    from app.models.extraction_job import ExtractionJob
    from app.core.tenant import tenant_scope
    db = SessionLocal()
    try:
        job_row = db.query(ExtractionJob).filter(ExtractionJob.id == job_id).first()
        owner_id = job_row.user_id if job_row else None
        with tenant_scope(owner_id):
            service = LeadAcquisitionService(db=db)
            service.execute_extraction(job_id)
    except Exception as e:
        logger.error(f"Erro no background job de extraÃ§Ã£o {job_id}: {e}")
    finally:
        db.close()

@router.post("", response_model=ExtractionJobResponse)
def create_extraction_job(
    job_in: ExtractionJobCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    selected_source = job_in.source or "google_scraper"
    if selected_source in ("google_scraper", "auto") and not settings.EXTRACTOR_ENABLED:
        raise HTTPException(
            status_code=403,
            detail=(
                "A extração via navegador (Google Maps) está disponível apenas na instalação local. "
                "Exporte o arquivo JSON no seu computador e use a opção de importar arquivo."
            ),
        )

    job = ExtractionJob(
        segment=job_in.segment,
        city=job_in.city,
        state=job_in.state,
        country=job_in.country,
        desired_qty=job_in.desired_qty,
        has_phone_filter=job_in.has_phone_filter,
        has_website_filter=job_in.has_website_filter,
        source=job_in.source or "google_scraper",
        auto_import=job_in.auto_import or False,
        campaign_id=job_in.campaign_id,
        status="pending"
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    # Tenta despachar para o Celery; se Celery não estiver rodando no host local, usa BackgroundTasks
    try:
        from app.tasks.extraction_tasks import run_extraction_job
        run_extraction_job.delay(job.id)
    except Exception as celery_err:
        logger.warning(f"Celery não disponível para dispatch imediato ({celery_err}). Usando FastAPI BackgroundTasks.")
        background_tasks.add_task(execute_job_in_background, job.id)

    return job

@router.get("/status")
def get_extractor_status():
    """Informa se a extração via navegador está habilitada nesta instalação."""
    return {
        "extractor_enabled": settings.EXTRACTOR_ENABLED,
        "import_format": EXTRACTION_FILE_FORMAT,
        "import_version": EXTRACTION_FILE_VERSION,
    }

@router.post("/import-file")
async def import_extraction_file(
    file: UploadFile = File(...),
    campaign_id: Optional[int] = Form(None),
    db: Session = Depends(get_db),
):
    """Importa o arquivo JSON exportado pelo extrator local, criando os leads
    e vinculando-os à campanha para iniciar a prospecção."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Arquivo vazio.")
    if len(raw) > EXTRACTION_FILE_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Arquivo muito grande. Limite de 10 MB por importação.")

    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(
            status_code=400,
            detail="Arquivo inválido: envie o JSON exportado pelo extrator local.",
        )

    from app.core.tenant import get_current_tenant
    service = LeadAcquisitionService(db=db)
    try:
        res = service.import_from_file(payload, campaign_id=campaign_id, user_id=get_current_tenant())
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        db.rollback()
        logger.error(f"Erro ao importar arquivo de extração: {e}")
        raise HTTPException(status_code=400, detail=str(e))

    return {
        "success": True,
        "job_id": res["job_id"],
        "campaign_id": res.get("campaign_id"),
        "imported_count": res["imported_count"],
        "total_saved": res["total_saved"],
        "duplicate_count": res["duplicate_count"],
        "message": (
            f"{res['imported_count']} contatos importados e vinculados à campanha. "
            "Eles já estão na fila de prospecção."
        ),
    }

def _auto_recover_job_if_possible(job: ExtractionJob, db: Session):
    """Auto-recupera jobs que concluíram a busca mas tiveram queda de conexão no momento do commit"""
    if job and job.status == "failed" and job.error_log and "'status': 'completed'" in job.error_log and not job.extracted_items:
        try:
            import re, ast
            m = re.search(r"'extracted_items':\s*Json\((\[.*?\])\)", job.error_log, re.DOTALL)
            if m:
                items = ast.literal_eval(m.group(1))
                job.extracted_items = items
                job.found_count = len(items)
                job.processed_count = len(items)
                job.status = "completed"
                job.error_log = None
                db.commit()
                db.refresh(job)
        except Exception as rec_err:
            logger.debug(f"Falha na auto-recuperação do job {job.id}: {rec_err}")

@router.get("", response_model=List[ExtractionJobResponse])
def list_extraction_jobs(skip: int = 0, limit: int = 50, db: Session = Depends(get_db)):
    jobs = db.query(ExtractionJob).order_by(ExtractionJob.created_at.desc()).offset(skip).limit(limit).all()
    for j in jobs:
        _auto_recover_job_if_possible(j, db)
    return jobs

@router.get("/{job_id}", response_model=ExtractionJobResponse)
def get_extraction_job(job_id: int, db: Session = Depends(get_db)):
    job = db.query(ExtractionJob).filter(ExtractionJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Tarefa de extração não encontrada")
    _auto_recover_job_if_possible(job, db)
    return job

@router.get("/{job_id}/export")
def export_extraction_job(
    job_id: int,
    selected_indices: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Exporta os contatos de uma extração no formato JSON aceito pela nuvem.
    `selected_indices` é uma lista separada por vírgula (opcional); sem ela exporta todos."""
    indices: Optional[List[int]] = None
    if selected_indices:
        try:
            indices = [int(part) for part in selected_indices.split(",") if part.strip() != ""]
        except ValueError:
            raise HTTPException(status_code=400, detail="Parâmetro selected_indices inválido.")

    service = LeadAcquisitionService(db=db)
    try:
        payload = service.build_export_file(job_id, selected_indices=indices)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    filename = f"prospectai-leads-{job_id}.json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@router.post("/{job_id}/import")
def import_selected_leads(
    job_id: int,
    req: ExtractionImportRequest,
    db: Session = Depends(get_db)
):
    """Importa seletivamente os estabelecimentos aprovados pelo usuário para a tabela de leads e campanhas"""
    service = LeadAcquisitionService(db=db)
    try:
        res = service.import_selected_leads(
            job_id=job_id,
            selected_indices=req.selected_indices,
            campaign_id=req.campaign_id
        )
        return {
            "success": True,
            "imported_count": res["imported_count"],
            "total_saved": res["total_saved"],
            "message": f"{res['imported_count']} leads importados com sucesso para a base!"
        }
    except Exception as e:
        logger.error(f"Erro ao importar leads do job {job_id}: {e}")
        raise HTTPException(status_code=400, detail=str(e))
