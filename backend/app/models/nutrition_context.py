from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String
from app.database.connection import Base


class UserNutritionContext(Base):
    __tablename__ = "user_nutrition_contexts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    mealmind_user_id = Column(Integer, nullable=True)
    mealmind_token = Column(String(1024), nullable=True)
    health_profile = Column(JSON, nullable=False, default=dict)
    diet_plan = Column(JSON, nullable=False, default=dict)
    recent_meals = Column(JSON, nullable=False, default=list)
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )