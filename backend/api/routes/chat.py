import difflib
import logging
import re
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select

from backend.core.chat_database import get_chat_session_factory
from backend.models.chat_models import ChatMessage, ChatSession
from backend.models.schemas import ChatRequest, ChatResponse
from backend.pipeline.nlidb import handle_request
from backend.pipeline.dev_users import ACTIVE_USER

router = APIRouter()
log = logging.getLogger("chat")

MAX_CONTEXT_MESSAGES = 6
_MIN_LENGTH = 3
_MIN_ALPHA = 2

_POLITENESS_PHRASES: dict[str, str] = {
    "hej": "Hej! Ställ gärna en fråga om din träning så hjälper jag dig.",
    "hejsan": "Hejsan! Vad kan jag hjälpa dig med idag?",
    "hallå": "Hallå! Fråga mig gärna om din träning.",
    "tja": "Tja! Vad kan jag hjälpa dig med?",
    "tack": "Varsågod! Är det något annat jag kan hjälpa dig med?",
    "tack så mycket": "Varsågod! Är det något annat du undrar över?",
    "tack så jättemycket": "Varsågod! Är det något mer jag kan hjälpa dig med?",
    "ok tack": "Varsågod! Är det något annat jag kan hjälpa dig med?",
    "okej tack": "Varsågod! Är det något annat jag kan hjälpa dig med?",
    "hej då": "Hej då! Välkommen tillbaka när du vill veta mer om din träning.",
    "ha det bra": "Tack, detsamma! Välkommen tillbaka.",
    "okej": "Okej! Ställ gärna en ny fråga om du undrar något.",
    "toppen": "Kul! Fråga gärna om du vill veta mer.",
    "perfekt": "Bra! Hör av dig om du har fler frågor.",
}

def _normalize(text: str) -> str:
    return re.sub(r"[^\w\s]", "", text.lower()).strip()

def _match_politeness(message: str) -> str | None:
    normalized = _normalize(message)
    matches = difflib.get_close_matches(normalized, _POLITENESS_PHRASES.keys(), n=1, cutoff=0.82)
    if matches:
        return _POLITENESS_PHRASES[matches[0]]
    return None


class MeResponse(BaseModel):
    role: str
    first_name: str


@router.get("/me", response_model=MeResponse)
async def me() -> MeResponse:
    return MeResponse(role=ACTIVE_USER["role"], first_name=ACTIVE_USER["first_name"])


@router.get("/sessions")
async def get_sessions() -> list[dict[str, Any]]:
    factory = get_chat_session_factory()
    async with factory() as db:
        result = await db.execute(
            select(ChatSession)
            .where(ChatSession.user_id == ACTIVE_USER["user_id"])
            .order_by(ChatSession.created_at.desc())
        )
        sessions = result.scalars().all()
        output = []
        for s in sessions:
            preview_result = await db.execute(
                select(ChatMessage.content)
                .where(ChatMessage.session_id == s.id, ChatMessage.role == "user")
                .order_by(ChatMessage.created_at.asc())
                .limit(1)
            )
            preview = preview_result.scalar_one_or_none() or "Ny konversation"
            output.append({
                "session_id": s.id,
                "created_at": s.created_at.isoformat() + "Z",
                "preview": preview[:60] + ("…" if len(preview) > 60 else ""),
            })
        return output


@router.get("/sessions/{session_id}/messages")
async def get_session_messages(session_id: str) -> list[dict[str, Any]]:
    factory = get_chat_session_factory()
    async with factory() as db:
        session_result = await db.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == ACTIVE_USER["user_id"],
            )
        )
        if not session_result.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Session not found")

        messages_result = await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc())
        )
        messages = messages_result.scalars().all()
        return [{"role": m.role, "content": m.content} for m in messages]


async def _get_or_create_session(session_id: str | None) -> str:
    factory = get_chat_session_factory()
    async with factory() as db:
        if session_id:
            result = await db.execute(
                select(ChatSession).where(
                    ChatSession.id == session_id,
                    ChatSession.user_id == ACTIVE_USER["user_id"],
                )
            )
            if result.scalar_one_or_none():
                return session_id

        new_session = ChatSession(id=str(uuid.uuid4()), user_id=ACTIVE_USER["user_id"])
        db.add(new_session)
        await db.commit()
        return new_session.id


def _strip_svar(summary: str) -> str:
    idx = summary.find(" | Svar: '")
    return summary[:idx] if idx != -1 else summary


async def _load_context(session_id: str) -> tuple[str, str, str]:
    factory = get_chat_session_factory()
    async with factory() as db:
        result = await db.execute(
            select(ChatMessage.context_summary, ChatMessage.query_data)
            .where(
                ChatMessage.session_id == session_id,
                ChatMessage.role == "assistant",
                ChatMessage.context_summary.isnot(None),
            )
            .order_by(ChatMessage.created_at.desc())
            .limit(MAX_CONTEXT_MESSAGES)
        )
        rows = result.fetchall()
        rows.reverse()  # oldest first
        summaries = [r[0] for r in rows if r[0]]
        latest_query_data = next((r[1] for r in reversed(rows) if r[1]), "")

        if summaries:
            sql_labeled, full_labeled = [], []
            for i, s in enumerate(summaries):
                label = "[SENASTE]" if i == len(summaries) - 1 else "[ÄLDRE]"
                sql_labeled.append(f"{label} {_strip_svar(s)}")
                full_labeled.append(f"{label} {s}")
            sql_context = "\n".join(sql_labeled)
            full_context = "\n".join(full_labeled)
        else:
            sql_context = full_context = ""

        log.info(f"[CONTEXT] Laddat från DB för session {session_id}:")
        log.info(f"[CONTEXT]   summaries ({len(summaries)} st): {sql_context[:300] or '(inga)'}")
        log.info(f"[CONTEXT]   query_data: {len(latest_query_data)} tecken" if latest_query_data else "[CONTEXT]   query_data: (ingen)")
        return sql_context, full_context, latest_query_data


async def _save_messages(session_id: str, user_text: str, result: dict) -> None:
    factory = get_chat_session_factory()
    async with factory() as db:
        db.add(ChatMessage(
            id=str(uuid.uuid4()),
            session_id=session_id,
            role="user",
            content=user_text,
        ))
        db.add(ChatMessage(
            id=str(uuid.uuid4()),
            session_id=session_id,
            role="assistant",
            content=result["message"],
            context_summary=result.get("context_summary"),
            query_data=result.get("query_data"),
        ))
        await db.commit()


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str) -> dict:
    factory = get_chat_session_factory()
    async with factory() as db:
        result = await db.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == ACTIVE_USER["user_id"],
            )
        )
        session = result.scalar_one_or_none()
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        await db.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
        await db.delete(session)
        await db.commit()
        return {"status": "ok"}


@router.post("/chat", response_model=ChatResponse)
async def chat(payload: ChatRequest) -> ChatResponse:
    user_message = payload.message.strip()

    if not user_message:
        return ChatResponse(
            status="error",
            type="validation_error",
            data={},
            message="Meddelandet får inte vara tomt.",
            session_id=payload.session_id or "",
        )

    alpha_count = sum(1 for c in user_message if c.isalpha())
    if len(user_message) < _MIN_LENGTH or alpha_count < _MIN_ALPHA:
        return ChatResponse(
            status="success",
            type="out_of_scope",
            data={},
            message="Jag förstod inte riktigt det där. Kan du formulera din fråga mer fullständigt?",
            session_id=payload.session_id or "",
        )

    politeness_reply = _match_politeness(user_message)
    if politeness_reply:
        return ChatResponse(
            status="success",
            type="out_of_scope",
            data={},
            message=politeness_reply,
            session_id=payload.session_id or "",
        )

    session_id = await _get_or_create_session(payload.session_id)
    sql_context, full_context, query_data = await _load_context(session_id)

    result = await handle_request(user_message, ACTIVE_USER, sql_context, full_context, query_data)

    if result["status"] == "success":
        await _save_messages(session_id, user_message, result)

    return ChatResponse(**result, session_id=session_id)
