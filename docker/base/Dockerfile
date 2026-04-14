# syntax=docker/dockerfile:1.7
FROM osrf/ros:humble-desktop

ARG SOURCE_REPO_URL=https://github.com/TFG-GO2-IkerPerez/TFG
ARG VCS_REF=local
ARG VERSION_TAG=local

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    ROS_DISTRO=humble \
    RMW_IMPLEMENTATION=rmw_cyclonedds_cpp

SHELL ["/bin/bash", "-lc"]

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    cmake \
    curl \
    git \
    iproute2 \
    iputils-ping \
    libasio-dev \
    libeigen3-dev \
    libtinyxml2-dev \
    pkg-config \
    python3-colcon-common-extensions \
    python3-pip \
    python3-rosdep \
    python3-vcstool \
    python3-venv \
    ros-humble-rmw-cyclonedds-cpp \
    ros-humble-rosbag2 \
    ros-humble-rosidl-default-generators && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /opt/tfg

LABEL org.opencontainers.image.title="robot-base" \
      org.opencontainers.image.source="${SOURCE_REPO_URL}" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.version="${VERSION_TAG}"
