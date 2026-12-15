import secrets
import string
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.models.lead import Lead
from app.models.message import Message
from app.models.campaign import Campaign
from app.models.campaign_lead import CampaignLead
from app.models.extraction_job import ExtractionJob
from app.models.conversation import Conversation, ConversationEvent
from app.models.generated_sequence import GeneratedSequence
from app.models.setting import Setting
from app.models.suppression_list import SuppressionList
from app.models.sending_daily_usage import SendingDailyUsage
from app.models.activity_log import ActivityLog
from app.models.whatsapp_instance import WhatsAppInstance
from app.api.v1.endpoints.auth import require_admin
from app.core.security import get_password_hash
from app.schemas.admin import (
    AdminUserCreate,
    AdminUserUpdate,
    AdminUserResponse,
    ResetPasswordRequest,
    InstanceLimitUpdate,
)

router = APIRouter(dependencies=[Depends(require_admin)])

ONLINE_STATES = ("conectado", "connected", "open", "online")


def _generate_password(length: int = 10) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _serialize_user(user: User, instances_count: int = 0, leads_count: int = 0) -> AdminUserResponse:
    return AdminUserResponse(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        plan=user.plan or "basico",
        is_active=bool(user.is_active),
        is_superuser=bool(user.is_superuser),
        max_instances=user.max_instances if user.max_instances is not None else 1,
        service_type=user.service_type or "trafego",
        instances_count=instances_count,
        leads_count=leads_count,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


@router.get("/stats")
def admin_stats(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    total_users = db.query(func.count(User.id)).scalar() or 0
    active_users = db.query(func.count(User.id)).filter(User.is_active == True).scalar() or 0
    total_instances = db.query(func.count(WhatsAppInstance.id)).scalar() or 0
    online_instances = db.query(func.count(WhatsAppInstance.id)).filter(
        func.lower(WhatsAppInstance.status).in_(ONLINE_STATES)
    ).scalar() or 0
    total_prospects = db.query(func.count(Lead.id)).filter(
        Lead.status.in_(["contatado", "respondeu", "interessado", "sem_interesse"])
    ).scalar() or 0
    total_messages_sent = db.query(func.count(Message.id)).filter(
        Message.status.in_(["enviado", "entregue", "lido"])
    ).scalar() or 0
    total_leads = db.query(func.count(Lead.id)).scalar() or 0

    return {
        "total_users": total_users,
        "active_users": active_users,
        "inactive_users": max(0, total_users - active_users),
        "total_instances": total_instances,
        "online_instances": online_instances,
        "offline_instances": max(0, total_instances - online_instances),
        "total_prospects": total_prospects,
        "total_messages_sent": total_messages_sent,
        "total_leads": total_leads,
    }


@router.get("/users")
def admin_list_users(
    search: Optional[str] = None,
    status: Optional[str] = None,
    plan: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    query = db.query(User)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(or_(User.full_name.ilike(term), User.email.ilike(term)))
    if status == "ativo":
        query = query.filter(User.is_active == True)
    elif status == "inativo":
        query = query.filter(User.is_active == False)
    if plan:
        query = query.filter(User.plan == plan)

    total = query.count()
    users = query.order_by(User.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    user_ids = [u.id for u in users]

    instances_map = {}
    leads_map = {}
    if user_ids:
        instances_map = dict(
            db.query(WhatsAppInstance.user_id, func.count(WhatsAppInstance.id))
            .filter(WhatsAppInstance.user_id.in_(user_ids))
            .group_by(WhatsAppInstance.user_id)
            .all()
        )
        leads_map = dict(
            db.query(Lead.user_id, func.count(Lead.id))
            .filter(Lead.user_id.in_(user_ids))
            .group_by(Lead.user_id)
            .all()
        )

    items = [
        _serialize_user(u, instances_map.get(u.id, 0), leads_map.get(u.id, 0))
        for u in users
    ]
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
        "items": items,
    }


@router.post("/users", response_model=AdminUserResponse)
def admin_create_user(payload: AdminUserCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=400, detail="E-mail já cadastrado")
    if payload.max_instances < 0:
        raise HTTPException(status_code=400, detail="Limite de instâncias inválido")

    user = User(
        full_name=payload.full_name.strip(),
        email=payload.email,
        hashed_password=get_password_hash(payload.password),
        plan=payload.plan or "basico",
        is_active=payload.is_active,
        max_instances=payload.max_instances,
        is_superuser=payload.is_superuser,
        service_type=payload.service_type or "trafego",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _serialize_user(user, 0, 0)


@router.get("/users/{user_id}", response_model=AdminUserResponse)
def admin_get_user(user_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    instances_count = db.query(func.count(WhatsAppInstance.id)).filter(WhatsAppInstance.user_id == user.id).scalar() or 0
    leads_count = db.query(func.count(Lead.id)).filter(Lead.user_id == user.id).scalar() or 0
    return _serialize_user(user, instances_count, leads_count)


@router.put("/users/{user_id}", response_model=AdminUserResponse)
def admin_update_user(
    user_id: int,
    payload: AdminUserUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")

    if payload.email and payload.email != user.email:
        if db.query(User).filter(User.email == payload.email, User.id != user_id).first():
            raise HTTPException(status_code=400, detail="E-mail já cadastrado")
        user.email = payload.email
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.password:
        user.hashed_password = get_password_hash(payload.password)
    if payload.plan is not None:
        user.plan = payload.plan
    if payload.is_active is not None:
        if user.id == admin.id and not payload.is_active:
            raise HTTPException(status_code=400, detail="Não é possível suspender o próprio usuário")
        user.is_active = payload.is_active
    if payload.max_instances is not None:
        if payload.max_instances < 0:
            raise HTTPException(status_code=400, detail="Limite de instâncias inválido")
        user.max_instances = payload.max_instances
    if payload.is_superuser is not None:
        if user.id == admin.id and not payload.is_superuser:
            raise HTTPException(status_code=400, detail="Não é possível remover o próprio acesso administrativo")
        user.is_superuser = payload.is_superuser
    if payload.service_type is not None:
        user.service_type = payload.service_type

    db.commit()
    db.refresh(user)
    return _serialize_user(
        user,
        db.query(func.count(WhatsAppInstance.id)).filter(WhatsAppInstance.user_id == user.id).scalar() or 0,
        db.query(func.count(Lead.id)).filter(Lead.user_id == user.id).scalar() or 0,
    )


@router.delete("/users/{user_id}")
def admin_delete_user(user_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="Não é possível excluir o próprio usuário")

    conv_ids = [c.id for c in db.query(Conversation.id).filter(Conversation.user_id == user_id).all()]
    if conv_ids:
        db.query(ConversationEvent).filter(ConversationEvent.conversation_id.in_(conv_ids)).delete(synchronize_session=False)
    db.query(Conversation).filter(Conversation.user_id == user_id).delete(synchronize_session=False)
    db.query(Message).filter(Message.user_id == user_id).delete(synchronize_session=False)
    db.query(GeneratedSequence).filter(GeneratedSequence.user_id == user_id).delete(synchronize_session=False)
    lead_ids = [l.id for l in db.query(Lead.id).filter(Lead.user_id == user_id).all()]
    campaign_ids = [c.id for c in db.query(Campaign.id).filter(Campaign.user_id == user_id).all()]
    if lead_ids or campaign_ids:
        cl_query = db.query(CampaignLead)
        if lead_ids and campaign_ids:
            cl_query = cl_query.filter(or_(CampaignLead.lead_id.in_(lead_ids), CampaignLead.campaign_id.in_(campaign_ids)))
        elif lead_ids:
            cl_query = cl_query.filter(CampaignLead.lead_id.in_(lead_ids))
        else:
            cl_query = cl_query.filter(CampaignLead.campaign_id.in_(campaign_ids))
        cl_query.delete(synchronize_session=False)
    if lead_ids:
        db.query(Message).filter(Message.lead_id.in_(lead_ids)).delete(synchronize_session=False)
    db.query(ExtractionJob).filter(ExtractionJob.user_id == user_id).delete(synchronize_session=False)
    db.query(Lead).filter(Lead.user_id == user_id).delete(synchronize_session=False)
    db.query(Campaign).filter(Campaign.user_id == user_id).delete(synchronize_session=False)
    db.query(Setting).filter(Setting.user_id == user_id).delete(synchronize_session=False)
    db.query(SuppressionList).filter(SuppressionList.user_id == user_id).delete(synchronize_session=False)
    db.query(SendingDailyUsage).filter(SendingDailyUsage.user_id == user_id).delete(synchronize_session=False)
    db.query(ActivityLog).filter(ActivityLog.user_id == user_id).delete(synchronize_session=False)
    db.query(WhatsAppInstance).filter(WhatsAppInstance.user_id == user_id).delete(synchronize_session=False)
    db.delete(user)
    db.commit()
    return {"status": "success", "message": "Usuário e dados vinculados excluídos com sucesso"}


@router.post("/users/{user_id}/reset-password")
def admin_reset_password(
    user_id: int,
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    new_password = (payload.password or "").strip() or _generate_password()
    if len(new_password) < 6:
        raise HTTPException(status_code=400, detail="A senha deve ter ao menos 6 caracteres")
    user.hashed_password = get_password_hash(new_password)
    db.commit()
    return {
        "status": "success",
        "message": "Senha redefinida com sucesso",
        "temporary_password": new_password if not (payload.password or "").strip() else None,
    }


@router.post("/users/{user_id}/toggle")
def admin_toggle_user(user_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="Não é possível alterar o status do próprio usuário")
    user.is_active = not bool(user.is_active)
    db.commit()
    return {"status": "success", "is_active": user.is_active}


@router.patch("/users/{user_id}/instances-limit")
def admin_set_instance_limit(
    user_id: int,
    payload: InstanceLimitUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    if payload.max_instances < 0:
        raise HTTPException(status_code=400, detail="Limite de instâncias inválido")
    user.max_instances = payload.max_instances
    db.commit()
    return {"status": "success", "max_instances": user.max_instances}


@router.get("/instances")
def admin_list_instances(
    search: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    query = db.query(WhatsAppInstance, User).join(User, User.id == WhatsAppInstance.user_id)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(or_(
            WhatsAppInstance.name.ilike(term),
            WhatsAppInstance.instance_name.ilike(term),
            User.full_name.ilike(term),
            User.email.ilike(term),
        ))
    total = query.count()
    rows = query.order_by(WhatsAppInstance.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    items = [
        {
            "id": inst.id,
            "name": inst.name,
            "instance_name": inst.instance_name,
            "status": inst.status,
            "is_default": inst.is_default,
            "user_id": owner.id,
            "owner_name": owner.full_name,
            "owner_email": owner.email,
            "created_at": inst.created_at.isoformat() if inst.created_at else None,
        }
        for inst, owner in rows
    ]
    return {"total": total, "page": page, "page_size": page_size, "items": items}
