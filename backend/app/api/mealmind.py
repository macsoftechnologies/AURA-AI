import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database.connection import get_db
from app.models.nutrition_context import UserNutritionContext
from app.models.user import User
from app.schemas.mealmind import MealMindConnectRequest, MealMindStatusResponse
from app.services.mealmind_service import fetch_mealmind_user_data, login_to_mealmind

router = APIRouter(prefix="/api/mealmind", tags=["MealMind"])
logger = logging.getLogger(__name__)


def _upsert_context(db: Session, user_id: int, token: str, data: dict) -> UserNutritionContext:
    ctx = db.scalar(
        select(UserNutritionContext).where(UserNutritionContext.user_id == user_id)
    )
    if not ctx:
        ctx = UserNutritionContext(user_id=user_id)
        db.add(ctx)

    ctx.mealmind_user_id = data["mealmind_user_id"]
    ctx.mealmind_token = token
    ctx.health_profile = data["health_profile"]
    ctx.diet_plan = data["diet_plan"]
    ctx.recent_meals = data["recent_meals"]
    db.commit()
    db.refresh(ctx)
    return ctx


@router.post("/connect", response_model=MealMindStatusResponse)
async def connect_mealmind(
    payload: MealMindConnectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    token = payload.token
    if not token:
        if not payload.email or not payload.password:
            raise HTTPException(
                status_code=400,
                detail="Provide either a MealMind token or email and password.",
            )
        try:
            token = await login_to_mealmind(payload.email, payload.password)
        except Exception as exc:
            logger.exception("MealMind login failed")
            raise HTTPException(status_code=401, detail=f"MealMind login failed: {exc}")

    try:
        data = await fetch_mealmind_user_data(token)
    except Exception as exc:
        logger.exception("Failed to fetch MealMind data")
        raise HTTPException(status_code=502, detail=f"Could not fetch MealMind data: {exc}")

    ctx = _upsert_context(db, current_user.id, token, data)
    return MealMindStatusResponse(
        connected=True,
        mealmind_user_id=ctx.mealmind_user_id,
        health_profile=ctx.health_profile,
        diet_plan=ctx.diet_plan,
        recent_meals=ctx.recent_meals,
        updated_at=ctx.updated_at,
    )


@router.post("/refresh", response_model=MealMindStatusResponse)
async def refresh_mealmind(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ctx = db.scalar(
        select(UserNutritionContext).where(UserNutritionContext.user_id == current_user.id)
    )
    if not ctx or not ctx.mealmind_token:
        raise HTTPException(status_code=404, detail="MealMind is not connected for this user.")

    try:
        data = await fetch_mealmind_user_data(ctx.mealmind_token)
    except Exception as exc:
        logger.exception("MealMind refresh failed")
        raise HTTPException(status_code=502, detail=f"MealMind refresh failed: {exc}")

    ctx = _upsert_context(db, current_user.id, ctx.mealmind_token, data)
    return MealMindStatusResponse(
        connected=True,
        mealmind_user_id=ctx.mealmind_user_id,
        health_profile=ctx.health_profile,
        diet_plan=ctx.diet_plan,
        recent_meals=ctx.recent_meals,
        updated_at=ctx.updated_at,
    )


@router.get("/status", response_model=MealMindStatusResponse)
def get_mealmind_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ctx = db.scalar(
        select(UserNutritionContext).where(UserNutritionContext.user_id == current_user.id)
    )
    if not ctx:
        return MealMindStatusResponse(connected=False)

    return MealMindStatusResponse(
        connected=True,
        mealmind_user_id=ctx.mealmind_user_id,
        health_profile=ctx.health_profile,
        diet_plan=ctx.diet_plan,
        recent_meals=ctx.recent_meals,
        updated_at=ctx.updated_at,
    )