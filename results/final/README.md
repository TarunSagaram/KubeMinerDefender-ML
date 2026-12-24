# Final comparison, 24 December 2026

The improved system (phases 5 to 7, Kyverno 1.20.0) against `results/baseline/` (the paper's
pipeline on Kyverno 1.19.2). Fresh cluster built by `scripts/16-run-final.sh`, 2 CPUs, all miners
harmless stand-ins. The memory cap is 5 GB here and was 4 GB for the baseline.

## Timing, 20 miners started across the cleanup minute (`timing.csv`), medians (lowest to highest)

| From process start to | Baseline | Improved |
|---|---|---|
| Miner slowed to 10m CPU | not done | 25 ms (18 to 252 ms) |
| Alert at the webhook | 12 ms (6 to 47) | 6.5 ms (4 to 102) |
| Deletion requested by Kyverno | 34 s (4 to 64) | 30 s (1 to 58) |
| Pod gone | 42 s (13 to 71), 4 over 60 s | 37 s (6 to 64), 1 over 60 s |

Labelling (webhook receives to pod patched) went from 12 ms (highest 256) to 104 ms (highest 382),
because the webhook now contains the pod and saves evidence first. The paper asks for under 500 ms.
Deletion still waits for the same one-minute schedule, so do not read the difference in "pod gone"
as an improvement.

## CPU used by a busy miner before removal, limit 0.25 CPU (`cpu.csv`, four runs)

| Baseline | Improved |
|---|---|
| 0.8 to 10.7 CPU seconds | 0.22 to 0.62 CPU seconds |

The baseline figure was read from inside the pod and includes a little sampling work. The improved
figure is read on the node.

## Cases (`scenarios.csv`, `../baseline/scenarios.csv`, `../baseline/paper_webhook.csv`), one run each

| Case | Baseline | Improved |
|---|---|---|
| Miner found by name or pool address | deleted | contained, then deleted |
| Renamed miner | missed | suspect: contained, kept |
| Renamed miner that contacts a pool port | not tested | deleted |
| Program started with mining options | not tested | deleted |
| `exec -a xmrig sleep` (paper, Figure 3) | missed | missed |
| Miner run by a Deployment | came back (3 pods, 2 deleted) | stayed stopped (1 pod) |
| Miner in another namespace | labelled, not deleted | labelled and contained, not deleted |
| Forged alert from another pod | paper's own listing deleted the pod | refused (`check-phase3.txt`) |
| Shell alert | paper's own listing deleted the pod | ignored |
| Shell, busy pod, web server | left alone | left alone (busy pod reported, `check-phase6.txt`) |

The first scenario run missed the pool-port case because the stand-in pool was not listening yet
(a 10m CPU limit made it slow to start). The scripts now wait for it, and the cases were rerun.
Both runs are in `run.log`.

## Cost of the defense (`overhead.csv`, 20 samples each)

| Cluster | CPU (percent of one CPU) | Memory |
|---|---|---|
| Baseline: without, then with the defense | 20.0 to 28.9 | 803 to 1913 MiB |
| Improved: without, then with the defense | 18.4 to 29.3 | 984 to 2103 MiB |

## Kyverno 1.19.2 and 1.20.0 (`cleanup-kyverno-*.txt`)

The `CleanupPolicy` on 1.19.2 and the `NamespacedDeletingPolicy` on 1.20.0 removed the same pods:
the miner-labelled pod in `miner-lab`. Both kept a suspect pod, an unlabelled pod and a
miner-labelled pod in another namespace.
