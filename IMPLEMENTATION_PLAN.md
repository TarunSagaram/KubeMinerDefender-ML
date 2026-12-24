# Implementation Plan: Paper Reproduction

## Goal

Recreate the baseline project described in `researchpaperf2.pdf`: a Kubernetes runtime defense workflow that detects a simulated cryptocurrency miner with Falco, forwards the alert through Falco Sidekick, labels the affected pod with a Flask webhook, and lets Kyverno remove that pod through a scheduled cleanup policy.

This phase reproduces and documents the paper’s described system. Work on improving the design is deferred.

## Source and scope

The attached paper is the source for the project requirements below. Its implementation method specifies Minikube, Falco, Falco Sidekick, a Python/Flask webhook using the Kubernetes API, and a Kyverno `CleanupPolicy`. It also describes telemetry based behavioral analytics in the abstract and introduction, but does not specify a telemetry component, metrics, or thresholds in the implementation method. The baseline must make this gap visible rather than claiming an analytics layer that has not been implemented.

Included:

- A reproducible local Kubernetes environment matching the paper’s Minikube setup as closely as possible.
- Falco runtime detection rule for the paper’s miner indicators (`xmrig` process or mining connection pattern).
- Falco Sidekick forwarding to an in-cluster webhook.
- Webhook service, deployment, and least-purpose RBAC to patch pod labels.
- Kyverno cleanup policy and the RBAC required by the paper’s approach.
- Safe controlled detection and end-to-end remediation checks, logs, and measured timings.
- Setup and teardown documentation and all manifests/configuration needed to reproduce the baseline.

Excluded from this phase:

- New detection methods, machine-learning models, policy redesign, or additional response actions.
- Production hardening or performance tuning beyond what is necessary to run the paper’s baseline.
- Any claims of successful telemetry analytics until a concrete paper-aligned telemetry design is agreed and implemented.

## Proposed repository layout

```text
.
├── README.md
├── docs/
│   ├── architecture.md
│   ├── reproduction-results.md
│   └── paper-gaps.md
├── falco/
│   └── rules.yaml
├── webhook/
│   ├── app.py
│   ├── requirements.txt
│   └── Dockerfile
├── k8s/
│   ├── namespaces.yaml
│   ├── webhook.yaml
│   ├── webhook-rbac.yaml
│   ├── kyverno-cleanup-policy.yaml
│   └── kyverno-cleanup-rbac.yaml
└── scripts/
    ├── setup.sh
    ├── deploy.sh
    ├── verify.sh
    └── teardown.sh
```

Keep exact resource versions and chart configuration in the repository once implementation begins, so later runs can recreate the environment. The paper does not provide pinned versions or complete install commands for all components.

## Architecture and expected flow

```text
Safe simulated miner behavior in a test pod
                 │
                 ▼
       Falco rule matches activity
                 │
                 ▼
      Falco Sidekick sends JSON alert
                 │
                 ▼
 Flask webhook resolves namespace and pod
                 │ patches label falco=miner
                 ▼
 Kyverno CleanupPolicy selects labeled pod
                 │ scheduled deletion
                 ▼
         Test pod is terminated
```

Capture component logs and timestamps at each transition. Report detection-to-label latency and detection-to-pod-deletion latency separately; the paper reports under 500 ms for the label patch and under 60 seconds for full remediation.

## Implementation phases

### 1. Establish and document the baseline environment

- Reproduce the paper’s stated environment: Fedora 42, Docker, Helm, kubectl, and Minikube with 4 GiB memory and 2 CPUs.
- Record installed tool and chart versions and the exact Minikube profile configuration.
- Check that the cluster has enough resources for Falco, Sidekick, Kyverno, and the webhook together.
- Document any host-specific deviation if the available machine cannot match Fedora 42 directly; do not silently substitute a different environment.

**Deliverable:** environment setup instructions and a healthy Minikube cluster.

### 2. Install runtime detection and alert forwarding

- Deploy Falco as a DaemonSet using the paper’s Helm based approach.
- Add a custom rule matching the paper’s `xmrig` process or `stratum+tcp` command-line indicator, with pod and namespace fields in the alert output.
- Deploy Falco Sidekick and configure its webhook destination to the in-cluster Flask service.
- Verify the rule loads and that a controlled matching event produces a structured alert containing Kubernetes pod identity.

**Deliverable:** Falco and Sidekick manifests/values plus evidence of an alert reaching the configured destination.

### 3. Implement the alert-to-label webhook

- Implement `POST /falco-alert` in Flask.
- Parse and validate the alert’s namespace and pod name before making an API call.
- Use in-cluster Kubernetes credentials when running in the cluster, with local kubeconfig support only where needed for development.
- Patch the target pod with `falco=miner` and log success or failure in a way that identifies the affected namespace and pod.
- Build a container image and deploy it with a ClusterIP Service.
- Add only the RBAC actions needed for the webhook to read the target pod and patch its labels.

**Deliverable:** webhook image, deployment/service manifests, RBAC, and a confirmed label patch from a delivered Falco alert.

### 4. Configure Kyverno remediation

- Install Kyverno.
- Create the paper’s `CleanupPolicy` selecting pods with `falco=miner` and a one-minute schedule.
- Configure and verify the controller permissions required to list/watch and delete matching pods.
- Confirm that a labeled test pod is deleted by the policy.

**Deliverable:** policy and any required RBAC manifests, with controller logs confirming deletion.

### 5. Run controlled end-to-end verification

Run two checks and keep their results distinct:

1. **Cleanup-only check:** create a benign pod already labeled `falco=miner`; confirm Kyverno removes it. This matches the paper’s sample command’s policy check, but does not validate Falco or the webhook.
2. **Full pipeline check:** create a benign test workload that safely triggers the custom Falco rule without running a real miner. Confirm Falco detection, Sidekick forwarding, webhook label patch, Kyverno selection, and pod deletion in order.

The paper’s example uses a BusyBox `sleep` pod pre-labeled `falco=miner`. That pod neither demonstrates the stated `xmrig`/mining-pattern detection nor exercises the webhook’s label patch. Preserve it only as a cleanup-only test; use a separate safe trigger for full-pipeline verification and document precisely how it matches the Falco rule.

Collect timestamps and component logs for each stage. Record pass/fail and observed latency, and compare results with the paper’s reported figures without assuming they will match on different hardware or versions.

**Deliverable:** repeatable verification script and `docs/reproduction-results.md` template/results.

### 6. Resolve the paper’s telemetry and reproducibility gaps

- Document that the paper claims behavior analytics via telemetry but does not define implementation details in its methodology.
- Before coding the telemetry portion, choose the minimum interpretation needed to reproduce that claim (for example, which resource signals to collect, from which component, and what constitutes a behavioral deviation). Keep that choice explicitly marked as an interpretation of the paper.
- Document any missing chart values, image tags, or version-specific API details that must be supplied to make the setup repeatable.

**Deliverable:** a paper-to-implementation traceability note distinguishing explicit instructions from unresolved details. Telemetry code is not considered part of the baseline until its expected behavior is defined.

## Acceptance criteria

- A fresh setup can create the documented local cluster and install all baseline components using repository instructions.
- A safe simulated event is observed by the configured Falco rule and is forwarded by Sidekick with usable pod identity.
- The webhook patches the intended pod with `falco=miner` using its Kubernetes service account.
- Kyverno’s cleanup policy deletes a matching pod on its configured schedule.
- The cleanup-only and full-pipeline checks are clearly distinguished, and logs/timings show which stages succeeded.
- The project documentation identifies the unspecified telemetry behavior and the mismatch in the paper’s sample test pod.
- No improvement work is mixed into the baseline reproduction.

## Risks and unresolved details to verify during implementation

- The paper’s Falco rule formatting and alert field names may require adjustment to the installed Falco version.
- The webhook assumes `output_fields.k8s.ns.name` and `output_fields.k8s.pod.name`; verify those fields are present in the actual Sidekick payload before relying on them.
- The paper shows a `kyverno.io/v2` `CleanupPolicy`; verify the installed Kyverno release serves that API and accepts the shown schedule/spec shape.
- The paper gives a broad cluster role for webhook pod patching. Limit it to the required namespace/resource where the installed API and architecture allow, and record any required broader scope.
- A genuine mining binary or pool connection is unnecessary for a safe reproduction. Use a benign trigger that exercises the exact rule condition and label the result as emulation.
- Telemetry/behavior analytics is underspecified, so the project must not imply it is present until a measurable baseline behavior is defined.

## Next step after plan review

Begin Phase 1 and create the project files and manifests for the baseline reproduction. Keep future improvements in a separate later phase.
