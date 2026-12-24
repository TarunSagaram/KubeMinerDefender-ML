# Cryptojacking defense in Kubernetes

Implementation of the Falco, Sidekick, webhook and Kyverno paper in WSL Ubuntu.

## Run (inside Ubuntu, from this folder)

    scripts/01-install-tools.sh   # once: Minikube 1.39.0, kubectl 1.35.0, Helm 4.3.3 in ~/.local/bin
    scripts/02-start-cluster.sh   # capped cluster with Calico
    scripts/03-install-falco.sh   # miner-lab namespace, Falco (chart 9.2.2), miner rule, Sidekick
    scripts/04-check-phase1.sh    # CPU cap and Falco alert check
    scripts/05-check-phase2.sh    # miner alerts reach the webhook address (only before step 06)
    scripts/06-deploy-webhook.sh  # build, unit-test and deploy the webhook (needs step 03)
    scripts/07-install-kyverno.sh # Kyverno 1.19.2 and the one-minute CleanupPolicy in miner-lab
    scripts/08-check-phase3.sh    # miner stand-in is labelled and deleted, fake alerts are refused
    scripts/09-fresh-cluster.sh   # delete the lab cluster, rebuild it all, measure the overhead
    scripts/10-run-baseline.sh    # baseline experiments, about 10 minutes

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
