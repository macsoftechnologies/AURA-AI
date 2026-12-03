from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel


class MealMindConnectRequest(BaseModel):
    token: Optional[str] = None
    email: Optional[str] = None
    password: Optional[str] = None


class MealMindStatusResponse(BaseModel):
    connected: bool
    mealmind_user_id: Optional[int] = None
    health_profile: dict[str, Any] = {}
    diet_plan: dict[str, Any] = {}
    recent_meals: list[Any] = []
    updated_at: Optional[datetime] = None