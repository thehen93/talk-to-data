# Talk to Data

This is a natural language-to-SQL chat app for querying a CoachOpt training-data database in Swedish.
It was created as a bachelor's thesis project in Information Systems in cooperation with CoachOpt AB.

## Screenshots

![Home page](docs/screenshots/home.png)

![Chat example](docs/screenshots/chat-example.png)

## Stack

- Python
- FastAPI
- Docker
- HTML/CSS
- Bootstrap
- jQuery
- OpenAI GPT-5.4

## Run

1. Create a `.env` file in the project root with `OPENAI_API_KEY` and `CHAT_DB_URL`.
   Add `DATABASE_URL` if you want to connect to an external MySQL database.
2. Start the app with `docker compose up --build`.
3. Open `http://localhost:3000`.

## Architecture

- `backend/` contains the FastAPI backend, database access, and OpenAI integration. Natural language questions are translated into SQL queries by GPT-5.4, which also explains the results back to the user in Swedish.
- `frontend/` contains the static frontend assets served by the backend.
- `docker-compose.yml` starts the FastAPI app and a separate PostgreSQL container for chat history.

## Database URLs

The app uses two database URLs:

- `CHAT_DB_URL` for the chat history database used by the FastAPI app.
- `DATABASE_URL` for the main SQL database when you want to connect to MySQL.

Example for a local MySQL database from Docker Desktop on Windows:

`DATABASE_URL=mysql+pymysql://root:your_password@host.docker.internal:3306/your_database`

Example PostgreSQL URL for the chat database in Docker Compose:

`CHAT_DB_URL=postgresql+asyncpg://tfes:tfeschat@chatdb:5432/tfes_chat`
