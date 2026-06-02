# syntax=docker/dockerfile:1.7
ARG BASE_IMAGE=tfg/robot-app-dev:local
FROM ${BASE_IMAGE}

ARG SOURCE_REPO_URL=https://github.com/TFG-GO2-IkerPerez/TFG
ARG VCS_REF=local
ARG VERSION_TAG=local
ARG TFG_SOURCE_FINGERPRINT=unknown
ARG TFG_COLCON_PACKAGES_SKIP=go2_video_bridge

USER root
WORKDIR /workspace
COPY . /workspace
RUN chown -R dev:dev /workspace

USER dev
SHELL ["/bin/bash", "-lc"]
RUN source /opt/ros/humble/setup.bash && \
    cd /workspace/ros2_ws && \
    colcon build --merge-install --packages-skip ${TFG_COLCON_PACKAGES_SKIP}

LABEL org.opencontainers.image.title="robot-release" \
      org.opencontainers.image.source="${SOURCE_REPO_URL}" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.version="${VERSION_TAG}" \
      io.tfg.source-fingerprint="${TFG_SOURCE_FINGERPRINT}"

CMD ["bash", "-lc", "source /opt/ros/humble/setup.bash && source /workspace/ros2_ws/install/setup.bash && python -m uvicorn voice_gateway.app:app --host 0.0.0.0 --port 8000"]
