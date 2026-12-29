# SP-12 Linux Server Production Dockerfile (OpenMetadata-First EW Model)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Ho_Chi_Minh \
    EW_PRODUCTION_MODE=true \
    EW_STORAGE_BACKEND=postgresql \
    EW_DATA_DIR=/var/lib/ew_model

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl tzdata postgresql-client \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash --uid 10001 ewops
WORKDIR /opt/ew_model

COPY datamind_deploy/requirements.txt /opt/ew_model/requirements.txt
RUN pip install --no-cache-dir -r /opt/ew_model/requirements.txt

COPY dq_ew /opt/ew_model/dq_ew
COPY live_lab/static/fonts /opt/ew_model/live_lab/static/fonts
COPY datamind_deploy /opt/ew_model/datamind_deploy
COPY deploy /opt/ew_model/deploy

RUN mkdir -p /var/lib/ew_model /var/log/ew_model /var/backups/ew_model \
    && chown -R ewops:ewops /opt/ew_model /var/lib/ew_model /var/log/ew_model /var/backups/ew_model

# Mã phiên bản hiển thị trên giao diện; truyền lúc build vì ảnh không chứa .git
ARG EW_GIT_SHA=""
ARG EW_GIT_BRANCH=""
ENV EW_GIT_SHA=$EW_GIT_SHA EW_GIT_BRANCH=$EW_GIT_BRANCH

USER ewops
EXPOSE 8766

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8766/readyz || exit 1

CMD ["python", "datamind_deploy/om_workspace_server.py", "--mode", "spm05", "--host", "0.0.0.0", "--port", "8766", "--production-mode"]
