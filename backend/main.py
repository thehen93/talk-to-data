import logging
from contextlib import asynccontextmanager
from pathlib import Path

logging.basicConfig(level=logging.INFO)

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.api.routes.chat import router as chat_router

BASE_DIR = Path(__file__).resolve().parent
CLIENT_DIR = BASE_DIR.parent / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    from sqlalchemy import text
    from backend.core.chat_database import get_chat_engine
    from backend.models.chat_models import Base
    async with get_chat_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Add query_data column if it doesn't exist yet
        await conn.execute(text(
            "ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS query_data TEXT"
        ))
    yield


app = FastAPI(title="TFES", lifespan=lifespan)
app.include_router(chat_router, prefix="/api")
app.mount("/css", StaticFiles(directory=CLIENT_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=CLIENT_DIR / "js"), name="js")
app.mount("/img", StaticFiles(directory=CLIENT_DIR / "img"), name="img")


@app.get("/")
async def read_index() -> FileResponse:
    return FileResponse(CLIENT_DIR / "index.html")
