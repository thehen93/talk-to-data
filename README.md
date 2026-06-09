# TFES

TFES is a small chat app for asking questions about training data in Swedish.

## Stack

- Python
- FastAPI
- Docker
- HTML/CSS
- Bootstrap
- jQuery

## Run

1. Create a `.env` file in the project root with `OPENAI_API_KEY`.
   Add `DATABASE_URL` if you want to connect to MySQL.
2. Start the app with `docker compose up --build`.
3. Open `http://localhost:3000`.

## Architecture

- `api/` contains the FastAPI backend and OpenAI integration.
- `client/` contains the static frontend.
- `docker-compose.yml` starts a single FastAPI container that serves both the page and the chat API.

## MySQL URI

The backend now supports URI-based SQL connections through `SQLDatabase.from_uri(...)`.

Example for a local MySQL database from Docker Desktop on Windows:

`DATABASE_URL=mysql+pymysql://root:your_password@host.docker.internal:3306/your_database`
