# Baseline results, 24 December 2026

The paper's pipeline with the fixes needed to make it work and to protect the webhook
(`rule_matching: all`, miner rule limited to new processes, token and network policy).
Fresh cluster, 2 CPUs and 4 GB, built by `scripts/09-fresh-cluster.sh`, then `scripts/10-run-baseline.sh`.
All miners were harmless stand-ins.

## Timing, 20 miners started across the cleanup minute (`timing.csv`)

| From process start to | Median | Lowest | Highest |
|---|---|---|---|
| Alert at the webhook | 12 ms | 6 ms | 47 ms |
| Deletion requested by Kyverno | 34 s | 4 s | 64 s |
| Pod gone | 42 s | 13 s | 71 s |

Labelling (webhook receives to pod patched): median 12 ms, highest 256 ms. All 20 were removed.
"Pod gone" is inflated: each batch removes 10 pods at once, and deleting 10 together took
about 5 s longer than deleting one (`teardown.txt`).

## CPU used before removal, miner limited to 0.25 CPU (`cpu.csv`)

0.8 to 10.7 CPU seconds over four runs, depending on where in the minute the miner started.

## Cases (`scenarios.csv`, `paper_webhook.csv`), one run each

- Removed: miner by name, miner by pool address.
- Missed: renamed miner, `exec -a xmrig sleep`.
- Left alone: shell in a normal pod, harmless busy pod, web server under light load.
- Miner in another namespace: labelled, not deleted (the policy covers `miner-lab` only).
- Miner run by a Deployment: came back (3 pods created, 2 deleted, in about 140 s).
- The paper's own webhook listing deleted a pod named in a forged alert, and a pod with only a
  shell alert (a real alert, replayed to it by hand). This version's network policy blocked the forged alert.

## Cost of the defense (`overhead.csv`, 20 samples each)

| Cluster | CPU (percent of one CPU) | Memory |
|---|---|---|
| Without the defense | 20.0 | 803 MiB |
| With Falco, Sidekick, webhook, Kyverno | 28.9 | 1913 MiB |
