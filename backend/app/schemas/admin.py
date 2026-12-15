from pydantic import BaseModel, EmailStr
from typing import Optional
from datetime import datetime


class AdminUserCreate(BaseModel):
    full_name: str
    email: EmailStr
    password: str
    plan: str = "basico"
    is_active: bool = True
    max_instances: int = 1
    is_superuser: bool = False
    service_type: str = "trafego"


class AdminUserUpdate(BaseModel):
    full_name: Optional[str] = None
    email: Optional[EmailStr] = None
    password: Optional[str] = None
    plan: Optional[str] = None
    is_active: Optional[bool] = None
    max_instances: Optional[int] = None
    is_superuser: Optional[bool] = None
    service_type: Optional[str] = None


class ResetPasswordRequest(BaseModel):
    password: Optional[str] = None


class InstanceLimitUpdate(BaseModel):
    max_instances: int


class AdminUserResponse(BaseModel):
    id: int
    full_name: str
    email: str
    plan: str
    is_active: bool
    is_superuser: bool
    max_instances: int
    service_type: str
    instances_count: int = 0
    leads_count: int = 0
    created_at: Optional[datetime] = None
    last_login_at: Optional[datetime] = None

    class Config:
        from_attributes = True
