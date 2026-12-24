# Cryptojacking defense in Kubernetes

Implementation of the Falco, Sidekick, webhook and Kyverno paper in WSL Ubuntu.

## Run (inside Ubuntu, from this folder)

    scripts/01-install-tools.sh   # once: Minikube 1.39.0, kubectl 1.35.0, Helm 4.3.3 in ~/.local/bin
    scripts/02-start-cluster.sh   # capped cluster with Calico
    scripts/03-install-falco.sh   # miner-lab namespace and Falco (chart 9.2.2)
    scripts/04-check-phase1.sh    # CPU cap and Falco alert check

Stop the cluster with `~/.local/bin/minikube stop -p cryptojack`.

## Notes

- Minikube 1.39.0 accepted `--cpus=2` here but did not limit the Docker container.
  `02-start-cluster.sh` sets the limit with `docker update` and fails if it is not in place.
- Phase 1 results: `results/phase1-check.txt`.
