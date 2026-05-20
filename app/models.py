from datetime import datetime, timezone
from sqlalchemy import Column, String, Integer, Text, DateTime, JSON, ForeignKey, Index
from sqlalchemy.orm import relationship
from app.database import Base

class User(Base):
    __tablename__ = "users"

    phone_number = Column(String(50), primary_key=True, index=True)
    name = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    metadata_json = Column(JSON, default=dict)

    # Relationships
    messages = relationship("MessageLog", back_populates="user", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<User phone_number={self.phone_number} name={self.name}>"

class MessageLog(Base):
    __tablename__ = "message_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    whatsapp_message_id = Column(String(100), unique=True, index=True, nullable=True)
    phone_number = Column(String(50), ForeignKey("users.phone_number", ondelete="CASCADE"), nullable=False, index=True)
    direction = Column(String(20), nullable=False)  # 'incoming' or 'outgoing'
    message_type = Column(String(30), nullable=False, default="text")  # 'text', 'interactive', 'media', etc.
    content = Column(Text, nullable=True)
    raw_payload = Column(JSON, default=dict)
    status = Column(String(20), nullable=False, default="received")  # 'received', 'sent', 'failed'
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    # Relationships
    user = relationship("User", back_populates="messages")

    # Index for sorting logs
    __table_args__ = (
        Index("idx_message_logs_created_at", "created_at"),
    )

    def __repr__(self):
        return f"<MessageLog id={self.id} direction={self.direction} phone_number={self.phone_number}>"
