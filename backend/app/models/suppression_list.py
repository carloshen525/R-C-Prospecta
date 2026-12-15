from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, UniqueConstraint
from app.database import Base

class SuppressionList(Base):
    __tablename__ = "suppression_list"
    __table_args__ = (
        UniqueConstraint("user_id", "phone", name="uq_suppression_user_phone"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    phone = Column(String(50), index=True, nullable=False)
    reason = Column(String(50), default="opt_out", nullable=False) # opt_out, manual_block, invalid_number
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
