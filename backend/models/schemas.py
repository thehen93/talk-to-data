from typing import Any, Literal

from pydantic import BaseModel


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None


class ChatResponse(BaseModel):
    status: Literal["success", "error"]
    type: Literal["validation_error", "db_error", "llm_error", "out_of_scope", "none"]
    data: dict[str, Any]
    message: str
    session_id: str = ""
