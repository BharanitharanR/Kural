FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MEMBANNK_HOST=0.0.0.0 MEMBANNK_PORT=8000 MEMBANNK_DATA_DIR=/data
WORKDIR /app
RUN pip install --no-cache-dir membannk==0.1.1 uvicorn
EXPOSE 8000
CMD ["uvicorn", "membannk.app:server_app", "--host", "0.0.0.0", "--port", "8000"]
