FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Ho_Chi_Minh \
    DQ_LAB_MODE=0

WORKDIR /app

COPY datamind_deploy/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY dq_ew /app/dq_ew
COPY live_lab /app/live_lab
COPY datamind_deploy /app/datamind_deploy

RUN useradd -m -u 10001 dqew && chown -R dqew:dqew /app
USER dqew

EXPOSE 8765

# BUG-10: dùng /healthz nhẹ thay vì /api/overview quét toàn bộ kho
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=3)"

CMD ["python", "/app/live_lab/web_app.py", "--host", "0.0.0.0", "--port", "8765"]
