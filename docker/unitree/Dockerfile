# syntax=docker/dockerfile:1.7
ARG BASE_IMAGE=tfg/robot-base:local
FROM ${BASE_IMAGE}

ARG SOURCE_REPO_URL=https://github.com/TFG-GO2-IkerPerez/TFG
ARG VCS_REF=local
ARG VERSION_TAG=local

ENV UNITREE_ROOT=/opt/unitree \
    UNITREE_INSTALL_ROOT=/opt/unitree/install \
    UNITREE_ROS2_ROOT=/opt/unitree/src/unitree_ros2 \
    UNITREE_SDK2_PYTHON_ROOT=/opt/unitree/src/unitree_sdk2_python

SHELL ["/bin/bash", "-lc"]

RUN apt-get update && apt-get install -y --no-install-recommends \
    libboost-all-dev \
    libfmt-dev \
    libspdlog-dev \
    libyaml-cpp-dev && \
    rm -rf /var/lib/apt/lists/*

RUN mkdir -p "${UNITREE_ROOT}/src" "${UNITREE_INSTALL_ROOT}"
WORKDIR /opt/unitree
COPY deps/robot.repos /tmp/robot.repos

RUN vcs import src < /tmp/robot.repos && \
    cd src/unitree_sdk2 && \
    cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="${UNITREE_INSTALL_ROOT}" && \
    cmake --build build -j"$(nproc)" && \
    cmake --install build

ENV CMAKE_PREFIX_PATH="${UNITREE_INSTALL_ROOT}:${CMAKE_PREFIX_PATH}" \
    LD_LIBRARY_PATH="${UNITREE_INSTALL_ROOT}/lib:${LD_LIBRARY_PATH}"

LABEL org.opencontainers.image.title="robot-unitree" \
      org.opencontainers.image.source="${SOURCE_REPO_URL}" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.version="${VERSION_TAG}"
