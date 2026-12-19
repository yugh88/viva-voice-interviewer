# Voice agent image for LiveKit Cloud (lk agent create/deploy builds this file).
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml ./
COPY packages ./packages
COPY apps/api ./apps/api
COPY apps/agent ./apps/agent
COPY apps/worker ./apps/worker
RUN python -m venv /venv && /venv/bin/pip install --upgrade pip && /venv/bin/pip install . psutil python-multipart email-validator python-dotenv

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 viva
WORKDIR /app
COPY --from=build /venv /venv
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 VIVA_ENV=production HF_HOME=/home/viva/.cache/huggingface
USER viva
RUN GNANI_API_KEY=build python -m viva_agent.main download-files
CMD ["python", "-m", "viva_agent.main", "start"]
