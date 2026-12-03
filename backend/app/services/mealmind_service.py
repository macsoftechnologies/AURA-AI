import asyncio
import logging
from datetime import date
import httpx
from app.core.config import MEALMIND_API_URL

logger = logging.getLogger(__name__)


async def login_to_mealmind(email: str, password: str) -> str:
    """Authenticate against MealMind and return the Bearer access token."""
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
        # Try JSON login first
        resp = await client.post(
            f"{MEALMIND_API_URL}/auth/login",
            json={"email": email, "password": password},
        )
        # Fallback for OAuth2 form-encoded FastAPI login
        if resp.status_code == 422:
            resp = await client.post(
                f"{MEALMIND_API_URL}/auth/login",
                data={"username": email, "password": password},
            )
        resp.raise_for_status()
        data = resp.json()
        token = data.get("access_token") or data.get("token")
        if not token:
            raise ValueError("MealMind login succeeded but no access token was returned.")
        return token


async def _safe_get_json(client: httpx.AsyncClient, url: str, headers: dict, default):
    """Fetch JSON from MealMind, returning `default` on 404 or non-critical errors."""
    try:
        resp = await client.get(url, headers=headers)
        if resp.status_code == 404:
            return default
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        logger.warning(f"MealMind GET {url} failed: {exc}")
        return default


async def fetch_mealmind_user_data(token: str) -> dict:
    """Fetch user ID, health profile, active diet plan, and today's meals from MealMind."""
    headers = {"Authorization": f"Bearer {token}"}
    today_str = date.today().isoformat()

    # Render free-tier backends may take ~20-30s to wake up on first request
    async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=15.0)) as client:
        me_resp = await client.get(f"{MEALMIND_API_URL}/auth/me", headers=headers)
        me_resp.raise_for_status()
        me_data = me_resp.json()
        mm_user_id = me_data.get("id") or me_data.get("user_id")
        if not mm_user_id:
            raise ValueError("Could not determine MealMind user ID from /auth/me.")

        profile_task = _safe_get_json(
            client, f"{MEALMIND_API_URL}/users/{mm_user_id}/profile", headers, {}
        )
        daily_plan_task = _safe_get_json(
            client, f"{MEALMIND_API_URL}/users/{mm_user_id}/diet-plan/date/{today_str}", headers, {}
        )
        weekly_plan_task = _safe_get_json(
            client, f"{MEALMIND_API_URL}/users/{mm_user_id}/diet-plan/weekly", headers, {}
        )
        meals_task = _safe_get_json(
            client, f"{MEALMIND_API_URL}/users/{mm_user_id}/meals?date={today_str}", headers, []
        )

        profile, daily_plan, weekly_plan, meals = await asyncio.gather(
            profile_task, daily_plan_task, weekly_plan_task, meals_task
        )

    diet_plan = daily_plan if daily_plan else weekly_plan
    if isinstance(meals, dict):
        meals = meals.get("meals") or meals.get("items") or []

    return {
        "mealmind_user_id": int(mm_user_id),
        "health_profile": profile if isinstance(profile, dict) else {},
        "diet_plan": diet_plan if isinstance(diet_plan, dict) else {"plan": diet_plan},
        "recent_meals": meals if isinstance(meals, list) else [],
    }