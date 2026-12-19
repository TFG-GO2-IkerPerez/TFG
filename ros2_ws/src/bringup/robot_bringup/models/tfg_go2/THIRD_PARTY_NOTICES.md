# TFG Go2 Visual - Third-Party Assets

This model deliberately separates visual fidelity from locomotion. The Go2
and arm meshes are visual-only; navigation, collision monitoring, odometry and
sensor topics remain implemented by the repository's validated simulation
substrate.

## Unitree Go2

- Source: `unitreerobotics/unitree_mujoco`
- Source revision: `ae6a8403e272733e9996ef59990880330496177f`
  (audited 2026-07-21)
- Imported path: `unitree_robots/go2/assets/*.obj`
- Local path: `meshes/go2/`
- License: BSD-3-Clause, reproduced in
  `LICENSE-UNITREE-MUJOCO-BSD-3-CLAUSE`

The upstream OBJ files reference Blender-generated MTL names that are not
distributed with the source repository. The vendored copies remove only those
orphan `mtllib`/`usemtl` header lines; vertex, normal, face and scale data remain
unchanged. Gazebo materials are assigned explicitly by `model.sdf`.

## Simulation Arm Proxy

Unitree has not published a reusable D1-T URDF/model at the time of this
integration. The simulation therefore uses the official Unitree Z1 visual
meshes as a clearly identified D1 stand-in. It is not presented as D1-T CAD and
is never enabled in hardware profiles.

- Source: `unitreerobotics/unitree_ros`
- Source revision: `aa0f5c68b5aba347bad409e71b6430407da758d7`
  (audited 2026-07-21)
- Imported path: `robots/z1_description/meshes/visual/*.dae`
- Local path: `meshes/z1/`
- License: BSD-3-Clause, reproduced in
  `LICENSE-UNITREE-ROS-BSD-3-CLAUSE`

The Unitree names and assets are used only to identify their origin. This TFG
is not endorsed by Unitree Robotics.
