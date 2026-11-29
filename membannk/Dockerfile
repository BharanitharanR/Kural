FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MEMBANNK_HOST=0.0.0.0 MEMBANNK_PORT=8000 MEMBANNK_DATA_DIR=/data
WORKDIR /app

# MemBannk imports PySide6/QtCore even for its HTTP server. The slim Python image
# does not include GLib, which Qt requires at import time.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir membannk==0.1.1 uvicorn
EXPOSE 8000
CMD ["uvicorn", "membannk.app:server_app", "--host", "0.0.0.0", "--port", "8000"]
