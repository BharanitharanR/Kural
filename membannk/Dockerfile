FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MEMBANNK_HOST=0.0.0.0 \
    MEMBANNK_PORT=8000 \
    MEMBANNK_DATA_DIR=/data \
    QT_QPA_PLATFORM=offscreen

WORKDIR /app

# MemBannk imports its PySide6/Qt desktop UI even when running only the HTTP
# server. Keep this container headless, but provide the Qt runtime libraries
# required by QtCore/QtGui/QtWidgets.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libglib2.0-0 \
        libegl1 \
        libgl1 \
        libdbus-1-3 \
        libfreetype6 \
        libfontconfig1 \
        libharfbuzz0b \
        libpng16-16 \
        libexpat1 \
        libxkbcommon0 \
        libxkbcommon-x11-0 \
        libx11-xcb1 \
        libxcb-cursor0 \
        libxcb-icccm4 \
        libxcb-image0 \
        libxcb-keysyms1 \
        libxcb-render-util0 \
        libxcb-xinerama0 \
        libxcb-xkb1 \
        libx11-6 \
        libxext6 \
        libxrender1 \
        libxi6 \
        libsm6 \
        libice6 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir membannk==0.1.1 uvicorn

# Fail the image build instead of discovering a missing Qt shared library
# only after docker compose has started the stack.
RUN python -c "import PySide6.QtCore; import PySide6.QtWidgets; import membannk.app; print('MemBannk server import OK')"

EXPOSE 8000
CMD ["uvicorn", "membannk.app:server_app", "--host", "0.0.0.0", "--port", "8000"]
