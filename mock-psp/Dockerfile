FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir fastapi==0.115.0 uvicorn[standard]==0.30.6 httpx==0.27.2 pydantic==2.9.2

COPY mock-psp/app.py /app/app.py

# Listen on 8000 like every other service. It previously listened on 8020, the
# HOST port, so wallet's in-network call to mock-psp:8000 was refused and every
# top-up failed with PSP_UNAVAILABLE (US-34).
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
