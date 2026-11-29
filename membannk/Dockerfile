FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MEMBANNK_HOST=0.0.0.0 \
    MEMBANNK_PORT=8000 \
    MEMBANNK_DATA_DIR=/data \
    QT_QPA_PLATFORM=offscreen \
    HF_HOME=/models/huggingface \
    TRANSFORMERS_CACHE=/models/huggingface/transformers \
    TORCH_HOME=/models/torch

WORKDIR /app

# MemBannk's current app.py imports Qt at module load, even when the container
# only runs the REST/MCP server. Keep the container headless but satisfy Qt's
# shared-library requirements. The build-time ldd/import check below guards
# against missing native libraries.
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
        libgomp1 \
        ffmpeg \
        git \
    && rm -rf /var/lib/apt/lists/*

# Install the published MemBannk package. Its pyproject dependencies include
# txtai workflows, Docling, PySide6, FastAPI, MCP and ngrok.
RUN pip install --no-cache-dir --prefer-binary membannk==0.1.1

# Check native Qt dependencies and application import during image build.
RUN python - <<'PY'
import glob
import os
import subprocess
import PySide6
from PySide6 import QtCore, QtGui, QtWidgets
from membannk import app

qt_lib = os.path.join(os.path.dirname(PySide6.__file__), "Qt", "lib")
libraries = glob.glob(os.path.join(qt_lib, "*.so"))
missing = []
for library in libraries:
    result = subprocess.run(["ldd", library], capture_output=True, text=True)
    if "not found" in result.stdout:
        missing.append((library, result.stdout))
if missing:
    raise SystemExit("\n".join(f"{path}\n{output}" for path, output in missing))
print("MemBannk package, Qt modules and app import OK")
PY

EXPOSE 8000

CMD ["uvicorn", "membannk.app:server_app", "--host", "0.0.0.0", "--port", "8000"]
