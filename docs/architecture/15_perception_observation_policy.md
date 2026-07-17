# Perception Observation Policy

Status: final policy. Scope: simulation and laboratory observation. This document
sets an operational policy; it does not change ROS topics, HRI contracts,
runtime authority, or robot capabilities.

Related documents: [06_Percepcion_sim_to_real.md](06_Percepcion_sim_to_real.md),
[09_scan_first_gate.md](09_scan_first_gate.md), and
[11_perception_lidar_camera_fusion.md](11_perception_lidar_camera_fusion.md).
When an implementation differs from this policy, the fail-closed behavior wins
until the discrepancy is resolved and validated.

## 1. Decision

The external orbital camera is the primary visual source in simulation and in
the laboratory whenever it is available, calibrated, healthy, fresh, and covers
the sector relevant to the current observation. The Go2 camera is auxiliary and
diagnostic: it may add a local view or help diagnose an ambiguity, but it does
not replace the primary source when the orbital source is unavailable.

LiDAR is used to validate horizontal occupancy, bearing, and distance. It is not
a source of object height, vertical pose, grasp point, contact geometry, or fine
manipulation clearance. A 2D detector plus LiDAR may produce a horizontally
localized observation only when calibration, synchronization, and association
are valid.

The robot does not perform a 360 degree turn by default or as part of this
observation policy. Coverage recovery is limited to static orbital observation
and an explicit, bounded LiDAR sweep for the required sector.

No component may infer Z, a grasp pose, gripper clearance, object orientation,
or a fine-contact result from the orbital camera, the Go2 camera, or 2D LiDAR.
Those claims require separately validated 3D sensing and an arm/manipulation
pipeline. Until then, the allowed result is observation or, where all existing
movement gates pass, a navigation candidate with horizontal evidence only.

## 2. Rationale

An external orbital view offers stable, broad, repeatable coverage without
moving the platform. This reduces motion used only to obtain perception and
makes simulation and laboratory observation comparable. The Go2 camera has a
robot-relative, narrower view that changes with pose, vibration, occlusion, and
link health; it is valuable corroboration but is not the default scene authority.

LiDAR supplies a conservative geometric check that a visual detection is
consistent with an occupied horizontal location. It prevents a camera-only 2D
detection from becoming a motion target, while avoiding false claims about
vertical geometry or manipulation precision.

The policy preserves the existing authority chain:

```text
sensor evidence -> perceptual observation -> HRI proposal
    -> SafetySupervisor and TaskManager -> motion decision
```

Perception never sends a motion command. A fresh observation is not a movement
permission, and a scan or turn never bypasses health, localization, geofence,
obstacle, confirmation, or hardware-profile gates.

## 3. Source Roles And Evidence

| Source | Normal role | Can establish | Cannot establish |
|---|---|---|---|
| External orbital camera | Primary visual source | scene presence, class, color, 2D image evidence, broad sector coverage | range by itself, Z, contact, grasp pose |
| Go2 camera | Auxiliary diagnostic source | robot-relative 2D corroboration and local diagnostics | global scene authority, primary inventory, Z, grasp pose |
| LiDAR | Horizontal validation | occupied bearing, horizontal distance, horizontal obstacle evidence | object class, height, object top, grasp point |
| Validated depth plus CameraInfo plus TF | Optional spatial source | declared 3D localization within its validated error bounds | grasp safety or contact success without manipulation validation |
| Simulation ground truth | Controlled simulation evidence | deterministic simulated position and coverage | real calibration, real latency, physical safety, real grasp feasibility |

Every published observation must retain its source, timestamp, freshness state,
localization state, and validation reason. Combining sources does not upgrade an
unsupported dimension: camera plus 2D LiDAR remains horizontal evidence unless a
separate validated 3D source is present.

## 4. Simulation To Real Matrix

| Concern | Simulation | Laboratory | Policy consequence |
|---|---|---|---|
| Primary view | Orbital camera or controlled scene view when available | Calibrated, healthy external orbital camera when available | Use it first for inventory and sector coverage |
| Go2 view | Auxiliary simulated robot camera | Auxiliary physical robot camera | Use for corroboration or local diagnosis, not silent primary replacement |
| Object inventory | Scenario/seed controlled inventory may initialize the scene | Live detections must be fresh and source-backed | Simulation inventory does not certify laboratory perception |
| Horizontal distance and occupancy | Known world state may validate simulation behavior | LiDAR or validated depth/TF must validate live horizontal geometry | Camera-only detections remain observation-only |
| Z and fine manipulation | Mock or modeled only | Unavailable unless separately validated end to end | Do not claim or expose fine grasp capability |
| Default coverage recovery | Refresh known inventory or stationary camera view | Stationary orbital review, then explicit bounded LiDAR sweep | No automatic 360 degree turn |
| Turn fallback | Not part of the observation contract | Not part of the observation contract | Any future movement requires a separate policy and validation |
| Movement decision | Existing simulation gates | Existing real safety and operator gates | This policy grants no new execution authority |

## 5. Coverage And Rescan Policy

### Normal path

1. Evaluate the orbital camera for health, calibration identity, freshness, and
   coverage of the sector relevant to the request.
2. Use its image evidence to update the observation inventory.
3. Where horizontal geometry is needed, require a valid LiDAR or validated depth
   association with synchronized timestamps and valid TF.
4. If the evidence is sufficient, publish the resulting observation state. Any
   later HRI or motion path still uses its existing gates.

The Go2 camera may be consulted at step 2 or 3 to corroborate a result or inspect
a locally occluded area. It must declare its own source and freshness; its image
must not overwrite orbital evidence merely because it is newer.

### Rescan triggers

A rescan is required when any condition below applies to the relevant sector:

- no usable orbital image exists, or the camera is unavailable, unhealthy,
  stale, uncalibrated, or has an invalid transform;
- the requested sector is outside the declared orbital field of view, is fully
  occluded, or lacks enough image quality for the requested observation;
- the inventory is missing, stale, explicitly invalidated, or inconsistent with
  the current scene revision;
- an object needed for a horizontal candidate has no valid synchronized LiDAR or
  depth association, has ambiguous association, or has invalid TF;
- the robot, camera mount, laboratory layout, or calibration-relevant setup has
  changed since the observation was accepted;
- a source disagreement cannot be explained conservatively, including class,
  sector, occupancy, or distance disagreement;
- an operator requests a new observation after a relevant environmental change.

An unsuccessful rescan does not reuse prior geometry as fresh. It leaves the
observation 2D-only, stale, unavailable, or blocked as appropriate.

### Recovery order

The recovery order is deliberately stationary first:

1. refresh or repair the orbital source if the sector should be covered;
2. obtain an auxiliary Go2 camera view without turning when it covers the sector;
3. run an explicit, bounded LiDAR sweep for the required sector when horizontal
   coverage needs refreshing;
4. request operator review or reposition the sensing setup outside autonomous
   execution when static sources and the LiDAR sweep cannot provide trustworthy
   coverage.

Simulation may exercise the same logical fallback to test the policy, but that
does not prove the physical maneuver or sensor coverage in the laboratory.

## 6. Explicit LiDAR Sweep

A 360 degree turn is forbidden as startup behavior, periodic maintenance, or a
response to every missing detection. A LiDAR sweep is permitted only for the
identified sector and when all of these conditions are true:

- the required sector and horizontal validation need are identified;
- the reason is recorded as a LiDAR coverage fallback, not as a generic
  exploration request;
- the active profile explicitly authorizes the sweep;
- sensor health, synchronization, TF, freshness, and the applicable scan-first
  gate are valid;
- the sweep is finite, sector-bounded, rate-limited, timeout-bounded, and logged;
- a loss of health aborts the sweep and keeps motion-dependent actions blocked;
- a new inventory and spatial-validation evaluation is completed after the turn.

The implementation must prefer the smallest LiDAR sector needed. A full 360
degree sweep is not implied by the word "rescan". Failure, timeout, partial
coverage, or unresolved ambiguity produces a fail-closed result and requires
operator review or another stationary sensing arrangement.

## 7. Hard Limits

- A 2D detection is informative only. It cannot contain or imply a navigable
  pose without validated spatial evidence.
- LiDAR association validates horizontal occupancy and distance only. It must
  not populate an asserted Z coordinate, object height, 6D pose, grasp point,
  gripper opening, or contact clearance.
- No source in this policy validates a fine grasp. `grasp_object`, gripper
  closure, and contact claims remain blocked in hardware until a separately
  validated arm, workspace, sensing, collision, and completion-evidence
  contract exists.
- Camera observations do not identify whether an object is graspable, stable,
  fragile, transparent, deformable, or safely reachable.
- A simulated grasp, mock state, or ground-truth Z is not evidence for the
  corresponding physical capability.
- A fresh inventory never auto-resumes a previously blocked action. The caller
  must re-evaluate the current request through the normal safety path.

## 8. Acceptance Evidence

Before relying on this policy in a laboratory session, retain evidence for the
specific run:

- active profile and whether a LiDAR sweep is authorized;
- orbital camera identity, calibration version, health, timestamp, and declared
  field of view;
- Go2 camera state if it was used as auxiliary evidence;
- LiDAR/depth calibration identity, timestamps, synchronization result, TF
  validity, and association outcome when horizontal geometry was used;
- rescan reason, sectors requested and covered, fallback decision, operator
  review where required, and final inventory state;
- any disagreement, rejection, timeout, or unavailable sensor condition.

These records support diagnosis and replay. They do not convert an observation
into proof of physical manipulation or movement completion.

## 9. Verification

This is a documentation-only policy. No runtime or HRI contract change is made
by this document, so no new behavior test is required. The applicable existing
validation remains the perception inventory, scan-first, LiDAR fusion, and real
safety test suites documented in the related architecture documents.

For this change, verify formatting and scope with:

```bash
git diff --check
git diff --no-index -- /dev/null docs/architecture/15_perception_observation_policy.md
git status --short
```
