# ASH-AI Dispatch Command Reference

Auto-generated from `src/ash_dispatch.py`.

## Offline Vector Metrics
- `clark` (`Clark`): `clark 1, 2, 3 | 2, 4, 6`
- `motyka` (`Motyka`): `motyka 1, 2, 3 | 2, 4, 6`
- `pearson` (`Pearson`): `pearson 1, 2, 3 | 2, 4, 6`
- `ruzicka` (`Ruzicka`): `ruzicka 1, 2, 3 | 2, 4, 6`
- `wavehedges` (`WaveHedges`): `wavehedges 1, 2, 3 | 2, 4, 6`

## Windows System & Hardware Inspectors
- **Listening ports summary**: `listening ports summary`
- **Top memory processes**: `top memory processes`
- **Top CPU processes**: `top cpu processes`
- **Startup apps summary**: `startup apps summary`
- **Battery health summary**: `battery health summary`
- **System health snapshot**: `system health snapshot`
- **Disk space summary**: `disk space summary`
- **Network adapters summary**: `network adapters summary`
- **GPU status summary**: `gpu status summary`

## Interactive Utilities
- **Port Lookup**: `who is on port 8080` / `check port 3000`
- **Clipboard Stats**: `clipboard stats`
- **Command List**: `dispatch help` / `list dispatch commands`

## Running the Test Suite
```powershell
& $venvPy -m pytest evals/test_policy.py evals/test_context.py evals/test_tasks.py evals/test_wake_router.py evals/test_dispatch.py -q
```
