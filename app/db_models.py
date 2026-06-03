from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

from app.database import Base


class EventRecord(Base):
    __tablename__ = "events"

    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(String(64), unique=True, index=True, nullable=False)
    store_id = Column(String(64), index=True, nullable=False)
    camera_id = Column(String(64), nullable=False)
    visitor_id = Column(String(64), index=True, nullable=False)
    event_type = Column(String(32), index=True, nullable=False)
    timestamp = Column(DateTime(timezone=True), index=True, nullable=False)
    zone_id = Column(String(64), index=True, nullable=True)
    dwell_ms = Column(Integer, nullable=True)
    is_staff = Column(Boolean, nullable=False, default=False)
    confidence = Column(Float, nullable=False)
    metadata_json = Column(Text, nullable=False, default="{}")


class TransactionRecord(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, index=True)
    store_id = Column(String(64), index=True, nullable=False)
    transaction_id = Column(String(64), unique=True, index=True, nullable=False)
    timestamp = Column(DateTime(timezone=True), index=True, nullable=False)
    basket_value_inr = Column(Float, nullable=False)
