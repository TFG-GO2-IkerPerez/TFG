# Simulation Object Catalog

## Purpose

The simulation uses a deterministic catalog instead of downloading arbitrary
Gazebo worlds or meshes at runtime. This keeps the scene reproducible, offline,
and compatible with the existing HRI graph, perception inventory, and Nav2
maps.

The external orbital camera is the primary simulated view. The mock Go2 camera
is auxiliary. The default scene does not require a 360 degree base turn.

## Available Classes

The local YOLO lab dataset declares these nine classes:

`person`, `bottle`, `cup`, `backpack`, `chair`, `ball`, `box`, `button`, `cone`.

The generator has a deterministic primitive model for all nine classes. It
does not depend on remote mesh downloads:

| Class | Local visual | Normal affordances |
| --- | --- | --- |
| ball | sphere with seam | approach, inspect, soft push in simulation |
| bottle | body, shoulder, neck, cap, label | approach, photo, inspect, simulated grasp |
| box | body, lid, tape, label | approach, photo, inspect |
| button | panel, light, independent plunger | approach, press in simulation |
| chair | seat, back, four legs | observe, photo, inspect |
| cup | body, rim, handle | observe, photo, inspect; fragile |
| person | torso, head, limbs | observe, greet/describe; no contact |
| cone | base, bands, tip | observe, photo, inspect |
| backpack | body, pocket, lid, straps, handle | observe, photo, inspect |

## Scenarios

`lab_interaction` is the compact deterministic action smoke. It contains the
ball, bottle, box, and button so that navigation and visible effects remain
fast and repeatable.

`lab_discovery` is the richer open-lab profile. With the default seed and
object-count policy it exposes eight discovered objects covering ball, bottle,
box, button, chair, cup, and person. Their positions are seeded, published by
the orbital inventory, and rendered as independent SDF entities. This is the
recommended profile for demonstrating natural inventory dialogue and changing
object layouts.

Cone and backpack geometry is implemented as an optional discovery extension,
but is not forced into the default eight-slot profile. They should only be
enabled after a dedicated scenario and reachability smoke proves that their
extra occupancy does not make the existing demo less reliable.

## Generation And Launch

The launcher generates the selected scenario, map, station SDF, object SDFs,
and manifest under `var/generated_scenarios/<scenario>` before starting Gazebo:

```bash
./scripts/run_voice_nav2_demo.sh \
  --backend mock \
  --scenario lab_discovery \
  --headless \
  --no-browser
```

The generated manifest records the scenario, object class, SDF, offline source,
and kinematic status. It is evidence of the simulation asset set, not a claim
that the corresponding physical object has been detected in the laboratory.

## Physical Effect Boundary

The current SDF entities are kinematic and gravity-disabled so that the
interaction timeline can update their poses deterministically. The runtime
proves visible state transitions, not emergent physics. Adding external meshes
or a contact/friction world is a separate experiment and must not replace the
stable action smoke until it has its own evidence.

## External Asset Admission

The local bundle under
`~/Documents/antigravity/friendly-einstein/gazebo_resources` was evaluated but
is not a project dependency and no file from it is versioned. The bundle has no
per-asset license or reproducible provenance, duplicates classes already covered
by the generator, and contains technical defects including missing textures,
incorrect scales, mesh collisions, incomplete inertia/friction data, and buttons
without an actuated state.

An external visual may only replace a generated visual after all of these gates
pass: documented source and license for mesh and textures; valid SDF with zero
Gazebo resource errors; scale within five percent of the semantic envelope;
primitive collision proxy; stable Nav2 reachability; unchanged HRI IDs and
affordances; and less than ten percent regression in startup time, real-time
factor, and CPU. The deterministic local catalog remains authoritative until
then.

## Verification

```bash
.venv/bin/python -m pytest -q \
  tests/test_gazebo_kinematic_object_spawn_contract.py \
  tests/test_environment_discovery.py \
  tests/test_simulation_product_experience.py \
  tests/test_sim_visualization_contract.py
```
