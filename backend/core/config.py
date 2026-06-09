import os

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = "gpt-5.4"
DATABASE_URL = os.getenv("DATABASE_URL", "")
CHAT_DB_URL = os.getenv("CHAT_DB_URL", "")
