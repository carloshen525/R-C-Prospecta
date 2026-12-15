from datetime import datetime, date
from sqlalchemy import Column, Integer, Date, Boolean, DateTime, ForeignKey, UniqueConstraint
from app.database import Base

class SendingDailyUsage(Base):
    __tablename__ = "sending_daily_usage"
    __table_args__ = (
        UniqueConstraint("user_id", "usage_date", name="uq_daily_usage_user_date"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    usage_date = Column(Date, index=True, nullable=False, default=date.today)
    contacts_sent_count = Column(Integer, default=0, nullable=False)
    limit_max = Column(Integer, default=30, nullable=False)
    is_limit_reached = Column(Boolean, default=False, nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
