FROM python:3.12-slim

WORKDIR /app

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --timeout 300 -r requirements.txt

COPY backend ./backend
COPY frontend ./frontend

EXPOSE 3000

ENV PYTHONUNBUFFERED=1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "3000"]
