# Windows Legacy Divergence Snapshot

This branch preserves the dirty Windows workspace that existed after the Ubuntu-native migration.

It is not the canonical development line. The canonical environment is the new native Ubuntu workspace at `~/TFG/TFG`.

Use this branch only as a rescue/reference branch:

- compare it against the Ubuntu-native branch;
- cherry-pick small, reviewed commits if useful;
- do not merge it wholesale without running the full Ubuntu validation suite;
- ignore `var/sync` and any local runtime artifacts.

Reason for preservation:

- the Windows working tree contained a large HRI/perception/lab-discovery diff;
- some changes may already exist in newer Ubuntu-native commits;
- some changes may be stale or superseded;
- preserving them in GitHub prevents losing potentially useful work while keeping the canonical branch clean.

Recommended review flow:

```bash
git fetch origin
git diff origin/feature/environment-discovery-hri...origin/archive/windows-legacy-divergence-20260706-002325 --stat
git diff origin/feature/environment-discovery-hri...origin/archive/windows-legacy-divergence-20260706-002325 -- docs ros2_ws scripts tests tools config
```

Only integrate changes after targeted review and Ubuntu-native tests.
