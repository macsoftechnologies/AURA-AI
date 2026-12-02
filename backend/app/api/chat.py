import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.schemas.chat import ChatRequest, ChatResponse
from app.services.llm.sarvam_service import generate_response
from app.core.config import SARVAM_LLM_MODEL
from app.core.dependencies import get_current_user
from app.database.connection import get_db
from app.models.user import User
from app.models.chat import Conversation, ConversationMessage

router = APIRouter(prefix="/api", tags=["Chat"])
logger = logging.getLogger(__name__)


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        # 1. Fetch or create the active conversation for this user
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

        # 2. Record the User's Message in Postgres
        user_msg = ConversationMessage(
            conversation_id=conv.id,
            user_id=current_user.id,
            role="user",
            content=request.message,
        )
        db.add(user_msg)
        db.commit()

        # 3. Pull last 8 messages for context memory window
        history_records = db.scalars(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conv.id)
            .order_by(ConversationMessage.id.desc())
            .limit(8)
        ).all()
        # Restore chronological order
        history_records = list(reversed(history_records))

        # Format history for Sarvam LLM
        formatted_history = [
            type("Msg", (), {"role": m.role, "content": m.content})
            for m in history_records[:-1]  # Exclude current message as it is passed in `request.message`
        ]

        # 4. Generate LLM Response
        answer = await generate_response(
            request.message,
            formatted_history,
        )

        # 5. Persist Assistant Response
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
        )

    except Exception as exc:
        logger.exception("Sarvam chat request failed")
        raise HTTPException(
            status_code=502,
            detail=f"AURA could not generate a response. ({str(exc)})",
        )
