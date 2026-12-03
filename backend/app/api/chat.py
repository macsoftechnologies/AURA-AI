import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.schemas.chat import ChatRequest, ChatResponse, RecommendedProduct
from app.services.llm.sarvam_service import generate_nutrition_recommendation
from app.services.freshioz_service import (
    build_catalog_search_url,
    filter_catalog_for_user,
    get_freshioz_catalog,
)
from app.core.config import SARVAM_LLM_MODEL
from app.core.dependencies import get_current_user
from app.database.connection import get_db
from app.models.user import User
from app.models.chat import Conversation, ConversationMessage
from app.models.nutrition_context import UserNutritionContext

router = APIRouter(prefix="/api", tags=["Chat"])
logger = logging.getLogger(__name__)


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        # 1. Fetch or create active conversation
        conv = db.scalar(
            select(Conversation)
            .where(Conversation.user_id == current_user.id)
            .order_by(Conversation.updated_at.desc())
        )
        if not conv:
            conv = Conversation(
                user_id=current_user.id,
                title=request.message[:40] if request.message else "Conversation",
            )
            db.add(conv)
            db.commit()
            db.refresh(conv)

        # 2. Record User Message
        user_msg = ConversationMessage(
            conversation_id=conv.id,
            user_id=current_user.id,
            role="user",
            content=request.message,
        )
        db.add(user_msg)
        db.commit()

        # 3. Pull last 8 messages for context window
        history_records = db.scalars(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conv.id)
            .order_by(ConversationMessage.id.desc())
            .limit(8)
        ).all()
        history_records = list(reversed(history_records))
        formatted_history = [
            type("Msg", (), {"role": m.role, "content": m.content})
            for m in history_records[:-1]
        ]

        # 4. Load synced MealMind context + live Freshioz catalog
        ctx = db.scalar(
            select(UserNutritionContext).where(UserNutritionContext.user_id == current_user.id)
        )
        health_profile = ctx.health_profile if ctx else {}
        diet_plan = ctx.diet_plan if ctx else {}
        recent_meals = ctx.recent_meals if ctx else []

        catalog = await get_freshioz_catalog()
        safe_catalog = filter_catalog_for_user(catalog, health_profile, diet_plan)
        catalog_by_id = {p["id"]: p for p in safe_catalog}

        # 5. Generate Diet-Aware LLM Response
        llm_result = await generate_nutrition_recommendation(
            message=request.message,
            history=formatted_history,
            health_profile=health_profile,
            diet_plan=diet_plan,
            recent_meals=recent_meals,
            catalog=safe_catalog,
        )
        answer = llm_result.get("reply") or "Here is what I found for you."

                # 6. Validate recommended IDs against real Freshioz catalog
        recommended_products: list[RecommendedProduct] = []
        seen_ids: set[str] = set()
        catalog_by_name = {p["name"].strip().lower(): p for p in safe_catalog}

        for item in llm_result.get("recommended_products") or []:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id") or "").strip()
            pname = str(item.get("name") or "").strip().lower()
            prod = catalog_by_id.get(pid) or catalog_by_name.get(pname)

            if prod and prod["id"] not in seen_ids:
                seen_ids.add(prod["id"])
                recommended_products.append(
                    RecommendedProduct(
                        id=prod["id"],
                        name=prod["name"],
                        category=prod["category"],
                        pack_size=prod["pack_size"],
                        price=prod["price"],
                        image_url=prod["image_url"],
                        reason=str(item.get("reason") or "Matches your MealMind diet plan"),
                        url=prod["url"],
                    )
                )

        # Fallback: word-overlap match against Freshioz product names mentioned in answer
        if not recommended_products and answer and safe_catalog:
            import re
            answer_words = set(re.findall(r"[a-z0-9]+", answer.lower()))
            stop_words = {"fresh", "new", "crop", "tender", "green", "red", "desi", "kg", "g", "pc", "pcs", "pack", "and", "the", "for", "with"}
            scored: list[tuple[int, dict]] = []

            for prod in safe_catalog:
                name_lower = prod["name"].strip().lower()
                if name_lower in answer.lower():
                    scored.append((100, prod))
                    continue
                prod_words = {
                    w for w in re.findall(r"[a-z0-9]+", name_lower)
                    if len(w) > 2 and w not in stop_words
                }
                overlap = len(prod_words & answer_words)
                if overlap > 0:
                    scored.append((overlap, prod))

            scored.sort(key=lambda x: x[0], reverse=True)
            for _, prod in scored[:4]:
                if prod["id"] not in seen_ids:
                    seen_ids.add(prod["id"])
                    recommended_products.append(
                        RecommendedProduct(
                            id=prod["id"],
                            name=prod["name"],
                            category=prod["category"],
                            pack_size=prod["pack_size"],
                            price=prod["price"],
                            image_url=prod["image_url"],
                            reason="Fits your MealMind diet plan and daily nutrition goals.",
                            url=prod["url"],
                        )
                    )

        logger.info(
            "Freshioz catalog=%d, matched_products=%d",
            len(safe_catalog),
            len(recommended_products),
        )

        # Fallback search card if requested item isn't currently in Freshioz's catalog
        if not recommended_products:
            for q in (llm_result.get("fallback_search_queries") or [])[:2]:
                q_str = str(q).strip()
                if q_str:
                    recommended_products.append(
                        RecommendedProduct(
                            id=f"SEARCH_{q_str.upper().replace(' ', '_')}",
                            name=f"Search '{q_str}' on Freshioz",
                            category="Catalog Search",
                            reason="Browse matching items on Freshioz",
                            url=build_catalog_search_url(q_str),
                        )
                    )

        # 7. Persist Assistant Response
        assistant_msg = ConversationMessage(
            conversation_id=conv.id,
            user_id=current_user.id,
            role="assistant",
            content=answer,
        )
        db.add(assistant_msg)
        db.commit()

        return ChatResponse(
            response=answer,
            model=SARVAM_LLM_MODEL,
            products=recommended_products,
        )

    except Exception as exc:
        logger.exception("Sarvam chat request failed")
        raise HTTPException(
            status_code=502,
            detail=f"AURA could not generate a response. ({str(exc)})",
        )