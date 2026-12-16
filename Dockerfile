FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    WENDA_OS_PROFILE=local \
    WENDA_OS_STATE_DB_PATH=/var/lib/wenda/state.sqlite \
    WENDA_OS_GRAPH_DB_PATH=/var/lib/wenda/graph.sqlite \
    WENDA_OS_BACKUP_DIR=/var/lib/wenda/backups \
    WENDA_PAIR_DIR=/var/lib/wenda/pairs

WORKDIR /app
COPY requirements/requirements-next.txt /app/requirements/requirements-next.txt
RUN python3 -m pip install --disable-pip-version-check --no-cache-dir -r requirements/requirements-next.txt \
    && useradd --system --create-home --home-dir /var/lib/wenda wenda \
    && chmod 0700 /var/lib/wenda

COPY requirements/requirements-handoff.txt /app/requirements/requirements-handoff.txt
COPY scripts/verify_trl_handoff.py /app/scripts/verify_trl_handoff.py
COPY backend/ /app/backend/
COPY docs/LOCAL_START.md docs/preview.png /app/docs/
COPY samples/ /app/samples/
COPY licence NOTICE.md /app/
USER wenda
EXPOSE 18080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:18080/api/health/ready', timeout=3).read()"

CMD ["python3", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "18080", "--no-proxy-headers", "--no-access-log"]
