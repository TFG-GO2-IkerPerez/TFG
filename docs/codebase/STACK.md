# Stack

Checked on 2026-07-05 from repository files, migration docs, scripts and host doctors.

## Runtime

- Ubuntu 22.04 native is the canonical host for this branch.
- ROS 2 Humble with `rmw_cyclonedds_cpp` is the real robotics runtime.
- Gazebo classic, RViz2, Nav2, slam_toolbox, TurtleBot3 and MoveIt are installed on the host for simulation and visualization.
- Docker Engine + Compose build the dev/mock/release images from `compose/compose.yaml` and `docker/*`.
- Python 3.10 is used for FastAPI services, tools, tests and host automation.
- FastAPI powers the Voice Gateway and Control Center HTTP/SSE surfaces.
- NVIDIA RTX 4060 acceleration is validated by `nvidia-smi` and OpenGL renderer checks.

## Python And ROS Packages

- Repo Python dependencies are declared in `requirements-dev.txt`.
- ROS packages live under `ros2_ws/src`, including `voice_gateway`, `control_center`, `task_manager`, `safety_supervisor`, `intent_parser`, `perception_bridge`, `go2_bridge`, `go2_video_bridge`, `robot_bringup` and `mock_hw`.
- ROS package manifests are the source of package boundaries via each `package.xml`.

## Tooling

- `scripts/bootstrap_ubuntu_tfg.sh` installs `.venv`, hooks, Docker login/builds and mock campaigns.
- `scripts/bootstrap_ubuntu_ros_gui.sh` and `scripts/bootstrap_ubuntu_robotics_tools.sh` prepare ROS/Gazebo/RViz/Nav2 tooling.
- `scripts/prepare_agent_toolchain.sh` builds an offline agent index in `var/agent_context/latest`.
- TurboVec is installed only in `.deps/agent-tools-venv` for offline agent/context indexing, not ROS runtime.
- Piper TTS assets are stored under `.deps/piper/voices`.

## Evidence

- `README.md`
- `requirements-dev.txt`
- `pytest.ini`
- `setup.cfg`
- `compose/compose.yaml`
- `scripts/README.md`
- `scripts/bootstrap_ubuntu_tfg.sh`
- `scripts/bootstrap_ubuntu_ros_gui.sh`
- `scripts/bootstrap_ubuntu_robotics_tools.sh`
- `scripts/prepare_agent_toolchain.sh`
- `config/perception/yolo26.yaml`
- `ros2_ws/src/*/*/package.xml`
- `docs/operations/13_Migracion_portatil_ubuntu_nuevo.md`
- `docs/status/09_reality_checkpoint_2026-06-26.md`

## Unknowns

- [TODO] Real Go2 physical-stop latency and vendor stop semantics remain pending supervised lab validation.
- [TODO] Final YOLO26 weights for the physical lab are configured by local file paths, but trained/accepted weights are not versioned in Git.
