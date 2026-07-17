# syntax=docker/dockerfile:1.7
ARG BASE_IMAGE=tfg/robot-unitree:local
FROM ${BASE_IMAGE}

ARG SOURCE_REPO_URL=https://github.com/TFG-GO2-IkerPerez/TFG
ARG VCS_REF=local
ARG VERSION_TAG=local
ARG TFG_DEPENDENCY_FINGERPRINT=unknown
ARG HOST_UID=1000
ARG HOST_GID=1000

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    TFG_REPO_ROOT=/workspace \
    VOICE_GATEWAY_ACTIVITY_ROOT=/workspace/var/voice_gateway_activity

SHELL ["/bin/bash", "-lc"]

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    net-tools && \
    rm -rf /var/lib/apt/lists/*

RUN if ! getent group "${HOST_GID}" >/dev/null; then groupadd --gid "${HOST_GID}" dev; fi && \
    if ! getent passwd "${HOST_UID}" >/dev/null; then useradd --uid "${HOST_UID}" --gid "${HOST_GID}" --create-home --shell /bin/bash dev; fi

WORKDIR /tmp/build
COPY requirements-dev.txt /tmp/build/requirements-dev.txt
COPY requirements-asr-gpu.txt /tmp/build/requirements-asr-gpu.txt
RUN python3 -m pip install \
    -r /tmp/build/requirements-dev.txt \
    -r /tmp/build/requirements-asr-gpu.txt \
    pre-commit vosk numpy opencv-python piper-tts && \
    python3 - <<'PY' > /etc/ld.so.conf.d/tfg-python-nvidia.conf
from pathlib import Path
import nvidia.cublas
import nvidia.cudnn

for module in (nvidia.cublas, nvidia.cudnn):
    print(Path(module.__path__[0]) / "lib")
PY
RUN ldconfig

RUN mkdir -p /workspace /workspace/var/voice_gateway_activity /opt/tfg_ws/build /opt/tfg_ws/install /opt/tfg_ws/log && \
    chown -R "${HOST_UID}:${HOST_GID}" /workspace /opt/tfg_ws /home/dev

USER dev
WORKDIR /workspace

ENV PYTHONPATH=/workspace/ros2_ws/src/core/intent_parser:/workspace/ros2_ws/src/core/safety_supervisor:/workspace/ros2_ws/src/mocks/mock_hw:/workspace/ros2_ws/src/core/task_manager:/workspace/ros2_ws/src/bridges/perception_bridge:/workspace/ros2_ws/src/apps/voice_gateway

LABEL org.opencontainers.image.title="robot-app-dev" \
      org.opencontainers.image.source="${SOURCE_REPO_URL}" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.version="${VERSION_TAG}" \
      io.tfg.dependencies-fingerprint="${TFG_DEPENDENCY_FINGERPRINT}"

CMD ["bash"]
