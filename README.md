# Cryptojacking defense in Kubernetes

Implementation of the Falco, Sidekick, webhook and Kyverno paper in WSL Ubuntu.

## Run (inside Ubuntu, from this folder)

    scripts/01-install-tools.sh   # once: Minikube 1.39.0, kubectl 1.35.0, Helm 4.3.3 in ~/.local/bin
    scripts/02-start-cluster.sh   # capped cluster with Calico
    scripts/03-install-falco.sh   # miner-lab namespace, Falco (chart 9.2.2), miner rule, Sidekick
    scripts/04-check-phase1.sh    # CPU cap and Falco alert check
    scripts/05-check-phase2.sh    # miner alerts reach the webhook address (only before step 06)
    scripts/06-deploy-webhook.sh  # build, unit-test and deploy the webhook (needs step 03)
    scripts/07-install-kyverno.sh # Kyverno 1.20.0 and the one-minute cleanup in miner-lab
    scripts/08-check-phase3.sh    # miner stand-in is labelled and deleted, fake alerts are refused
    scripts/09-fresh-cluster.sh   # delete the lab cluster, rebuild it all, measure the overhead
    scripts/10-run-baseline.sh    # baseline experiments, about 10 minutes
    scripts/11-check-phase5.sh    # miner is slowed, isolated, recorded, and its Deployment stays down
    scripts/12-install-prometheus.sh  # reports pods running hot against their own CPU limit
    scripts/13-check-phase6.sh    # renamed miners, the suspect level and the CPU report, about 5 minutes
    scripts/14-install-prevention.sh  # prevention policies, report only ("enforce" also blocks)
    scripts/15-check-phase7.sh    # reports first, then blocking in miner-lab
    scripts/16-run-final.sh       # fresh cluster and the final experiments, about 25 minutes

Stop the cluster with `~/.local/bin/minikube stop -p cryptojack`.

## Notes

- Minikube 1.39.0 accepted `--cpus=2` here but did not limit the Docker container.
  `02-start-cluster.sh` sets the limit with `docker update` and fails if it is not in place.
- Phase 1 results: `results/phase1-check.txt`.
- Falco must run with `rule_matching: all`. With the default, the built-in rule
  "Drop and execute new binary in container" matched a copied `xmrig` program first,
  and the miner rule never fired (`results/phase2-default-matching.txt`).
- Calico's network setup on the node also raises that built-in rule as Critical, with no pod name.
  The webhook must act only on the miner rule and ignore alerts without a pod name.
- The command in the paper's Figure 3 (`exec -a xmrig sleep`) is not detected: the process name stays `sleep`.
- Phase 2 results: `results/phase2-check.txt`. A real alert: `webhook/tests/fixtures/miner-alert.json`.
- Falco's event timestamps were about 24 s behind the clock under WSL2. Time the pipeline from
  a timestamp written inside the pod, not from the alert's `time` field.
- Phase 3 results: `results/phase3-check.txt`.
- Phase 4 baseline results: `results/baseline/README.md` (git tag `baseline`).

## Containment (phase 5, `results/phase5-check.txt`)

On a miner alert the webhook lowers the pod's CPU to 10m in place, blocks its network, saves the
alert, pod definition and logs as a ConfigMap in `falco`, labels the pod, and scales the owning
Deployment to zero if the namespace has the label `miner-response/scale-owner: "true"`.

Limits:
- A connection already open when the miner is detected stays open until the pod is deleted.
- Network policies only add permissions, so another policy that allows the pod's traffic still applies.
- A pod with no resources set cannot have a CPU limit added in place.
- Evidence includes the pod definition, with any values written directly into its environment.

`scripts/10-run-baseline.sh` overwrites `results/baseline/`. To reproduce the baseline, check out
the `baseline` tag first.

## Detection levels (phase 6, `results/phase6-check.txt`)

| Signal | Level | What happens |
|---|---|---|
| `xmrig` or `stratum+tcp` (the paper's rule), or mining-only options | `falco=miner` | contained, deleted, owner stopped |
| A program that was not in the image, or a connection to a common pool port | `falco=suspect` | contained and kept |
| Both kinds of weak signal on one pod | `falco=miner` | as above |
| Over 80% of the pod's own CPU limit for 2 minutes | Prometheus alert only | nothing is changed |

The cluster now runs with 5 GB of memory instead of 4 GB.

Limits:
- A suspect can be harmless, for example a container that installs a tool and runs it. It stays
  isolated until someone removes the `falco` label and restores its CPU, or deletes it.
- A renamed miner built into the image, with its settings in a file and a pool on an ordinary
  port such as 443, raises only the CPU report.
- Refused or blocked connections do not trigger the pool-port rule.
- The CPU report is visible in Prometheus (`/api/v1/alerts`). Nothing sends it onward.

## Prevention (phase 7, `results/phase7-check.txt`)

Two rules: every container needs a CPU limit, and images must be Docker official images or come from
`registry.k8s.io`. They report in every namespace except the system ones, and refuse pods in
namespaces labelled `miner-response/prevention: enforce` (miner-lab).

Limits:
- In miner-lab the namespace default adds a missing CPU limit before the rule looks, so that rule
  only refuses pods in enforced namespaces that have no default.
- The image list is short on purpose. Other registries and publishers have to be added to
  `k8s/prevention-enforce.yaml` and `k8s/prevention-audit.yaml`.
- It does not stop a miner copied into a running, approved container. Detection covers that.
- Only pods are judged, so a Deployment with a refused image is accepted but its pods are not created.

## Final results (phase 8)

`results/final/README.md` compares the improved system with the paper's pipeline.
