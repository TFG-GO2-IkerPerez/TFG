# D1 Simulation-Only Boundary

## Decision

The D1 arm is permanently simulation-only for this project. It will not be
connected to the Go2, installed on the real platform, or used for physical
motion in the laboratory. No real D1 bridge, MoveIt hardware path, arm
calibration, or hardware arm authorization is part of the deployment target.

The simulation keeps the D1 mock because it is useful for demonstrating the HRI
contract: approach, press, grasp, lift, release, and visible action-state
transitions. Those transitions are simulation evidence only.

## Runtime Boundary

- `SIMULATION`: the mock D1 may render and animate supported interactions.
- `HARDWARE_*`: the D1 capability remains disabled and fail-closed, regardless
  of language-model output, perception, or UI selection.
- The real robot workstream is limited to locomotion, sensors, safety, and the
  external orbital camera. It must never inherit a simulated arm command.
- A local model, Gemini, the HRI graph, and the Control Center cannot publish
  an arm command to hardware.

The hardware compose profile and launcher keep the D1 capability flag at zero.
The safety and task layers retain defensive arm contracts for offline regression
coverage; those tests do not imply that a physical D1 will be deployed.

## Simulation Evidence

The following effects may be shown in Gazebo/RViz2 and in the Control Center:

| Interaction | Simulation evidence |
| --- | --- |
| `push_object` | object pose changes during the push phase |
| `press_button` | button plunger moves and returns |
| `grasp_object` | closing, lifting, holding, lowering, and release phases |
| `gripper_open` / `gripper_close` | visible mock gripper state |

Gazebo loads the arm as the separate kinematic entity `tfg_go2_d1_visual`. Its
controller reads the world pose of `tfg_go2::go2_trunk_link` and applies smooth
forward kinematics only to collision-free visual links. The arm therefore
follows the robot and remains visible, but it has no joint, inertial or contact
path back into the mobile Go2 model. This model-level isolation prevents arm
animation from changing base pose or odometry.

The Go2 body shell and sensors remain fixed presentation links on the validated
differential-drive substrate. The IMU is fixed to `base_link`; RViz retains the
combined Go2 and arm URDF so its semantic joint display matches Gazebo. Neither
display claims force, friction, contact stability or physical grasp success. A
live release check rejects non-finite odometry, unexpected rest drift, or more
than three degrees of body roll/pitch.

## Verification

Use the simulation smoke for visible interaction evidence:

```bash
./scripts/smoke_simulation_visible_interactions_live.sh
```

The smoke must be run only against a simulation already started in
`SIMULATION`. It must never be used as a hardware readiness gate.

## User-Facing Language

Public dialogue should say that the arm action is being demonstrated in the
simulation. It should not suggest that the Go2 has a physical arm or that a
simulated grasp proves a real manipulation capability.
