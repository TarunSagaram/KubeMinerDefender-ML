# Runtime defense against cryptojacking in Kubernetes

A working implementation of the paper *Multi-Layered Runtime Defense Against Cryptocurrency Mining
in Kubernetes: Integrating Falco, Policy Engines, and Behavior Analytics* by Tarun Sagaram, Swetha P
and Prasad B Honnavalli, followed by rule-based improvements and a measured comparison of the two.

Falco watches what containers run, a small webhook acts on the alerts, and Kyverno removes and
prevents bad pods. Everything runs in a CPU-capped Minikube cluster under WSL Ubuntu, and every
"miner" in the tests is a harmless stand-in.

## Results at a glance

"Paper's pipeline" means the paper's design with the fixes needed to make it work and to protect the
webhook (git tag `baseline`).

| | Paper's pipeline | Improved |
|---|---|---|
| Miner slowed down after | not slowed | **25 ms** (median) |
| CPU a busy miner used | 0.8 to 10.7 CPU seconds | **0.22 to 0.62** |
| Renamed miner | missed | **isolated**, deleted if it contacts a pool port |
| Miner run by a Deployment | came back | **stayed stopped** |
| Forged alert from another pod | the paper's webhook listing deleted a pod | **refused** |
| Cleanup engine | Kyverno 1.19.2 `CleanupPolicy` | Kyverno 1.20.0 `DeletingPolicy` |

## How it works

```mermaid
flowchart TD
    V["Kyverno admission policies<br/>CPU limit required, approved images only"] -->|allowed| P["Pod runs"]
    P --> F["Falco rules (eBPF)"]
    F --> S["Falco Sidekick"]
    S -->|"alert + secret token"| W["Webhook"]
    W -->|"strong signal"| M["falco=miner"]
    W -->|"one weak signal"| U["falco=suspect"]
    M --> C["Contain: CPU cut to 10m, network blocked,<br/>evidence saved"]
    U --> C
    M --> K["Kyverno cleanup, every minute"]
    K --> D["Pod deleted"]
    M --> O["Deployment scaled to 0<br/>(namespaces that opt in)"]
    U --> H["Kept for a person to check"]
    P -.-> R["Prometheus: reports pods over 80%<br/>of their CPU limit, changes nothing"]
```

| Signal | Level | What happens |
|---|---|---|
| `xmrig` or `stratum+tcp` (the paper's rule), or mining-only options | `falco=miner` | contained, deleted, owner stopped |
| A program that was not in the image, or a connection to a common pool port | `falco=suspect` | contained and kept |
| Both kinds of weak signal on one pod | `falco=miner` | as above |
| Over 80% of the pod's own CPU limit for 2 minutes | report only | a Prometheus alert |

## Results

The charts are drawn from the CSV files in `results/` by `experiments/plot_results.py`.

### CPU used by the miner before it was removed

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/cpu-used-dark.svg">
  <img alt="Column chart of CPU seconds used before removal. Paper's pipeline: 0.8, 10.7, 7.9 and 4.1. Improved: 0.62, 0.54, 0.35 and 0.22." src="docs/images/cpu-used-light.svg">
</picture>

In the paper's pipeline the miner runs at full speed until the next cleanup. The improved system cuts
its CPU as soon as the alert arrives. The paper-pipeline numbers were read from inside the pod and
include a little sampling work. The improved ones were read on the node.

### Time until the miner is stopped

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/time-to-stop-dark.svg">
  <img alt="Line chart of 20 miners. Pod removal takes up to about 70 seconds in both systems and depends on when the miner started. The improved system cuts CPU within a fraction of a second every time." src="docs/images/time-to-stop-light.svg">
</picture>

Removal still follows the one-minute cleanup schedule, so both "pod gone" lines look alike. The
difference is that the improved system has already slowed and isolated the miner. The single point at
5.7 s is a miner that started just before a cleanup run.

| Median of 20 (lowest to highest) | Paper's pipeline | Improved |
|---|---|---|
| Alert reaches the webhook | 12 ms (6 to 47) | 6.5 ms (4 to 102) |
| Miner CPU cut | not done | 25 ms (18 to 252) |
| Pod labelled, after the alert arrives | 12 ms (up to 256) | 104 ms (up to 382) |
| Pod gone | 42 s (13 to 71) | 37 s (6 to 64) |

Labelling is slower because the webhook contains the pod and saves evidence first. It stays within the
paper's 500 ms.

### What each system catches

| Case (one run each) | Paper's pipeline | Improved |
|---|---|---|
| Miner found by name or pool address | deleted | contained, then deleted |
| Renamed miner | missed | isolated as a suspect, kept |
| Renamed miner that contacts a pool port | not tested | deleted |
| Program started with mining options | not tested | deleted |
| `exec -a xmrig sleep` (paper, Figure 3) | missed | missed |
| Miner run by a Deployment | came back | stayed stopped |
| Miner in another namespace | labelled, not deleted | labelled and contained, not deleted |
| Shell, harmless busy pod, web server | left alone | left alone (busy pod reported) |

### What the defense costs

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/overhead-dark.svg">
  <img alt="Column charts of cluster CPU and memory. Paper's pipeline: CPU 20 to 28.9 percent of one CPU, memory 803 to 1913 MiB. Improved: CPU 18.4 to 29.3 percent, memory 984 to 2103 MiB." src="docs/images/overhead-light.svg">
</picture>

The improved cluster has a 5 GB memory cap to make room for Prometheus. The baseline run had 4 GB.

Full numbers: [`results/final/`](results/final/README.md) and [`results/baseline/`](results/baseline/README.md).

## Prevention

Two Kyverno rules: every container needs a CPU limit, and images must be Docker official images or
come from `registry.k8s.io`. They report in every namespace except the system ones, and refuse pods
in namespaces labelled `miner-response/prevention: enforce` (only `miner-lab` here).

## Run it

You need Ubuntu (WSL2 works) with Docker running, a kernel with BTF, about 8 GB of memory, `python3`
and `openssl`. All commands run from this folder.

```bash
scripts/01-install-tools.sh   # once: Minikube, kubectl and Helm into ~/.local/bin, no sudo
scripts/16-run-final.sh       # builds everything on a fresh cluster and runs the experiments, about 25 minutes
```

`16-run-final.sh` deletes any existing `cryptojack` cluster and overwrites `results/final/`.
Stop the cluster with `~/.local/bin/minikube stop -p cryptojack`.

<details>
<summary>Step by step, with a check after each stage</summary>

| Script | What it does |
|---|---|
| `02-start-cluster.sh` | capped cluster with Calico |
| `03-install-falco.sh` | `miner-lab` namespace, Falco, miner rules, Sidekick |
| `04-check-phase1.sh` | CPU cap and Falco alert check |
| `05-check-phase2.sh` | miner alerts reach the webhook address (only before step 06) |
| `06-deploy-webhook.sh` | build, unit-test and deploy the webhook |
| `07-install-kyverno.sh` | Kyverno and the one-minute cleanup |
| `08-check-phase3.sh` | miner is labelled and deleted, fake alerts are refused |
| `11-check-phase5.sh` | miner is slowed, isolated, recorded, and its Deployment stays down |
| `12-install-prometheus.sh` | the high-CPU report |
| `13-check-phase6.sh` | renamed miners, the suspect level and the CPU report |
| `14-install-prevention.sh` | prevention policies, report only (`enforce` also blocks) |
| `15-check-phase7.sh` | reports first, then blocking in `miner-lab` |

`09-fresh-cluster.sh` and `10-run-baseline.sh` reproduce the paper's pipeline. Check out the
`baseline` tag before running them.
</details>

## Layout

| Folder | Contents |
|---|---|
| `falco/` | Falco settings and the miner rules |
| `webhook/` | the Flask webhook, its Dockerfile and unit tests |
| `k8s/` | namespace, webhook, cleanup, prevention and Prometheus manifests |
| `scripts/` | numbered setup and check scripts |
| `experiments/` | experiment, check and chart code |
| `results/` | recorded output of every phase |

Versions used: Minikube 1.39.0, Kubernetes 1.35.0, Falco 0.45.2, Kyverno 1.20.0, Prometheus 3.17.0,
Python 3.13 and Flask 3.1.3.

## Things that needed fixing along the way

- Falco must run with `rule_matching: all`. With the default, a built-in rule matched a copied
  `xmrig` program first and the miner rule never fired.
- Minikube accepted `--cpus=2` but did not limit the container, so the start script sets the limit
  with `docker update` and fails if it is not in place.
- Falco's event times were about 24 s behind the clock under WSL2, so timings use a timestamp written
  inside the pod.
- Calico's node programs raise Falco's "new binary" rule with no pod name. The webhook ignores alerts
  without a pod name.

## Limitations

- A renamed miner built into the image, with its settings in a file and a pool on an ordinary port
  such as 443, raises only the CPU report.
- `exec -a xmrig sleep` is not detected, because the process name stays `sleep`.
- A suspect can be harmless, for example a container that installs a tool and runs it. It stays
  isolated until someone removes the `falco` label and restores its CPU, or deletes it.
- A connection already open when the miner is detected stays open until the pod is deleted.
- Refused or blocked connections do not trigger the pool-port rule.
- A pod with no resources set cannot have a CPU limit added in place.
- Evidence includes the pod definition, with any values written directly into its environment.
- A miner copied into a running, approved container is not prevented, only detected.
- These are lab results from one single-node cluster with stand-in miners. Case results come from one
  run each.

## Next

Detecting cryptojacking with eBPF telemetry and machine learning. The saved alerts, evidence and CPU
metrics can become its training data.
