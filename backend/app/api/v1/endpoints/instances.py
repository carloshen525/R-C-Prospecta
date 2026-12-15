import re
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.models.setting import Setting
from app.models.whatsapp_instance import WhatsAppInstance
from app.api.v1.endpoints.auth import get_current_user
from app.schemas.instance import InstanceCreate, InstanceUpdate, InstanceResponse
from app.services.evolution.client import EvolutionAPIClient

router = APIRouter(dependencies=[Depends(get_current_user)])


def _slug_instance_name(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", name.strip()).strip("-").lower()
    return slug or "instancia"


def _user_defaults(db: Session) -> dict:
    settings_map = {s.key: s.value for s in db.query(Setting).all()}
    return {
        "url": settings_map.get("EVOLUTION_API_URL", ""),
        "key": settings_map.get("EVOLUTION_API_KEY", ""),
    }


def _refresh_status(instance: WhatsAppInstance, db: Session) -> str:
    defaults = _user_defaults(db)
    client = EvolutionAPIClient(
        base_url=instance.api_url or defaults["url"],
        api_key=instance.api_key or defaults["key"],
        instance_name=instance.instance_name,
    )
    ok, _, _ = client.check_connection()
    instance.status = "conectado" if ok else "desconectado"
    db.commit()
    return instance.status


@router.get("", response_model=List[InstanceResponse])
def list_instances(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return db.query(WhatsAppInstance).order_by(WhatsAppInstance.created_at.asc()).all()


@router.post("", response_model=InstanceResponse)
def create_instance(payload: InstanceCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    current_count = db.query(func.count(WhatsAppInstance.id)).scalar() or 0
    max_allowed = current_user.max_instances if current_user.max_instances is not None else 1
    if current_count >= max_allowed:
        raise HTTPException(status_code=403, detail="Você atingiu o limite de instâncias do seu plano.")

    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Informe um nome para a instância")

    defaults = _user_defaults(db)
    instance_name = (payload.instance_name or _slug_instance_name(payload.name)).strip()
    from app.core.tenant import tenant_scope
    with tenant_scope(None):
        duplicate = db.query(WhatsAppInstance).filter(WhatsAppInstance.instance_name == instance_name).first()
    if duplicate and duplicate.user_id != current_user.id:
        raise HTTPException(status_code=400, detail="Já existe uma instância com este identificador. Escolha outro nome.")
    is_first = current_count == 0

    instance = WhatsAppInstance(
        name=payload.name.strip(),
        instance_name=instance_name,
        api_url=(payload.api_url or defaults["url"] or "").strip() or None,
        api_key=(payload.api_key or defaults["key"] or "").strip() or None,
        status="desconectado",
        is_default=is_first,
    )
    db.add(instance)
    db.commit()
    db.refresh(instance)

    try:
        _refresh_status(instance, db)
    except Exception:
        pass
    return instance


@router.put("/{instance_id}", response_model=InstanceResponse)
def update_instance(
    instance_id: int,
    payload: InstanceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    instance = db.query(WhatsAppInstance).filter(WhatsAppInstance.id == instance_id).first()
    if not instance:
        raise HTTPException(status_code=404, detail="Instância não encontrada")
    if payload.name is not None:
        instance.name = payload.name.strip()
    if payload.instance_name is not None:
        instance.instance_name = payload.instance_name.strip()
    if payload.api_url is not None:
        instance.api_url = payload.api_url.strip() or None
    if payload.api_key is not None:
        instance.api_key = payload.api_key.strip() or None
    db.commit()
    db.refresh(instance)
    try:
        _refresh_status(instance, db)
    except Exception:
        pass
    return instance


@router.delete("/{instance_id}")
def delete_instance(instance_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    instance = db.query(WhatsAppInstance).filter(WhatsAppInstance.id == instance_id).first()
    if not instance:
        raise HTTPException(status_code=404, detail="Instância não encontrada")
    was_default = instance.is_default
    db.delete(instance)
    db.commit()
    if was_default:
        another = db.query(WhatsAppInstance).order_by(WhatsAppInstance.created_at.asc()).first()
        if another:
            another.is_default = True
            db.commit()
    return {"status": "success", "message": "Instância removida com sucesso"}


@router.post("/{instance_id}/default", response_model=InstanceResponse)
def set_default_instance(instance_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    instance = db.query(WhatsAppInstance).filter(WhatsAppInstance.id == instance_id).first()
    if not instance:
        raise HTTPException(status_code=404, detail="Instância não encontrada")
    db.query(WhatsAppInstance).filter(
        WhatsAppInstance.user_id == current_user.id,
        WhatsAppInstance.id != instance_id,
    ).update({"is_default": False}, synchronize_session=False)
    instance.is_default = True
    db.commit()
    db.refresh(instance)
    return instance


@router.post("/{instance_id}/test", response_model=InstanceResponse)
def test_instance(instance_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    instance = db.query(WhatsAppInstance).filter(WhatsAppInstance.id == instance_id).first()
    if not instance:
        raise HTTPException(status_code=404, detail="Instância não encontrada")
    _refresh_status(instance, db)
    db.refresh(instance)
    return instance


@router.get("/{instance_id}/qrcode")
def get_instance_qrcode(instance_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    import httpx

    instance = db.query(WhatsAppInstance).filter(WhatsAppInstance.id == instance_id).first()
    if not instance:
        raise HTTPException(status_code=404, detail="Instância não encontrada")
    defaults = _user_defaults(db)
    base_url = (instance.api_url or defaults["url"] or "").strip().rstrip("/")
    api_key = (instance.api_key or defaults["key"] or "").strip()
    if not base_url or not api_key:
        raise HTTPException(status_code=400, detail="Configure a URL e API Key da Evolution")
    try:
        with httpx.Client(timeout=15.0, verify=False) as client:
            res = client.get(
                f"{base_url}/instance/connect/{instance.instance_name}",
                headers={"apikey": api_key},
            )
            if res.status_code != 200:
                raise HTTPException(status_code=400, detail=f"Evolution retornou {res.status_code}")
            return res.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Falha ao obter QR Code: {e}")
