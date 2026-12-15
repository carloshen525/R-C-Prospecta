from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class InstanceCreate(BaseModel):
    name: str
    instance_name: Optional[str] = None
    api_url: Optional[str] = None
    api_key: Optional[str] = None


class InstanceUpdate(BaseModel):
    name: Optional[str] = None
    instance_name: Optional[str] = None
    api_url: Optional[str] = None
    api_key: Optional[str] = None


class InstanceResponse(BaseModel):
    id: int
    user_id: int
    name: str
    instance_name: str
    api_url: Optional[str] = None
    status: str
    is_default: bool
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True
