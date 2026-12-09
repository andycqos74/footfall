# syntax=docker/dockerfile:1
FROM python:3.12-slim

ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
ARG TORCH_VERSION=2.15.0
ARG TORCHVISION_VERSION=0.29.2

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    YOLO_CONFIG_DIR=/tmp/Ultralytics \
    YOLO_AUTOINSTALL=false \
    YOLO_OFFLINE=true \
    YOLO_MODEL=/opt/models/yolo11n.pt \
    OPENCV_FFMPEG_CAPTURE_OPTIONS="rtsp_transport;tcp" \
    DATA_DIR=/data \
    TZ=Europe/London

WORKDIR /app

# CPU-only torch first, so ultralytics does not pull in the multi-GB CUDA build.
RUN pip install --index-url "${TORCH_INDEX_URL}" \
        "torch==${TORCH_VERSION}" "torchvision==${TORCHVISION_VERSION}"

COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements.txt -r requirements-dev.txt \
 # ultralytics depends on the GUI build of OpenCV, which needs libGL; swap in the headless one.
 && pip uninstall -y opencv-python \
 && pip install --force-reinstall --no-deps "$(grep '^opencv-python-headless' requirements.txt)"

# Bake the model weights into the image so the container never downloads at runtime.
RUN mkdir -p /opt/models && cd /opt/models \
 && YOLO_OFFLINE=false python -c "from ultralytics import YOLO; YOLO('yolo11n.pt')" \
 && test -s /opt/models/yolo11n.pt

COPY app ./app
COPY tests ./tests

# Non-root user; it joins the host's video group via group_add in docker-compose.yml for USB cameras.
RUN useradd --uid 1000 --create-home footfall \
 && mkdir -p /data && chown footfall:footfall /data
USER footfall
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4).status == 200 else 1)"

CMD ["python", "-m", "app.main"]
