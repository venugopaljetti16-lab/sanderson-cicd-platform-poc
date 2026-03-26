# sanderson-cicd-platform-poc

**CI/CD Platform POC — DevOps Engineer (Sanderson)**

Demonstrates end-to-end DevOps platform engineering: CI/CD pipeline orchestration with deployment quality gates, container health monitoring with remediation signals, and production rollback decision logic.

---

## Modules

### 1. `pipeline_orchestrator.py` — CI/CD Pipeline Orchestrator
Production-grade pipeline lifecycle management:
- **Stage execution tracking** — required vs optional stages; pipeline overall status derived from required stage results only
- **Deployment quality gates** — evaluates test pass rate (≥95%), code coverage (≥70%), security scan status, and performance regression (≤10%) before promoting to each environment
- **Gate decisions** — PROCEED / BLOCK / WARN_PROCEED with detailed blocker and warning lists
- **Rollback trigger logic** — auto-rollback on required stage failure in production; deploy-stage-specific rollback for non-prod
- **Pipeline metrics** — overall success rate, production success rate, rollback count

```python
orchestrator = PipelineOrchestrator()
gate = DeploymentGate("prod-gate", DeploymentEnvironment.PRODUCTION, test_pass_rate=0.94, ...)
result = orchestrator.evaluate_gate(gate)
# result.decision → GateDecision.BLOCK
# result.blockers → ["Test pass rate 94.0% below minimum 95.0%."]
```

### 2. `container_health_monitor.py` — Container Health Monitor
Kubernetes workload health assessment with actionable remediation:
- **CrashLoopBackOff detection** — identifies crash-looping pods (≥5 restarts or CrashLoopBackOff phase) → ROLLBACK signal
- **Availability assessment** — HEALTHY (≥80%), DEGRADED (50–80%), UNAVAILABLE (<50%) → SCALE_UP / PAGE_ONCALL
- **Resource pressure** — CPU ≥800m and memory ≥400MB warnings per pod
- **Pending pod detection** — stuck pods signal node pressure → SCALE_UP recommendation
- **Fleet summary** — healthy/degraded/critical counts, rollback recommendation counts

```python
monitor = ContainerHealthMonitor()
result = monitor.assess(DeploymentSnapshot("api-server", desired=3, ready=1, ...))
# result.health → DeploymentHealth.UNAVAILABLE
# result.remediation → RemediationAction.PAGE_ONCALL
```

---

## Tests

```bash
pytest test_platform.py -v
```

**22 tests — all passing:**

| Suite | Tests | Coverage |
|---|---|---|
| `TestPipelineOrchestrator` | 13 | Gate evaluation, rollback logic, optional stage handling, metrics |
| `TestContainerHealthMonitor` | 9 | Crash loop, availability thresholds, resource pressure, fleet summary |

---

## Tech Stack

- **Language:** Python 3.11 (stdlib only — no runtime dependencies)
- **Test framework:** pytest
- **DevOps patterns demonstrated:** CI/CD pipeline gates, container health monitoring, deployment rollback
- **Cloud services:** Kubernetes workload patterns, deployment lifecycle

---

## Skills Demonstrated

| Skill | Evidence |
|---|---|
| CI/CD pipeline engineering | Quality gate evaluation, stage orchestration, rollback signals |
| Container/Kubernetes operations | Pod health assessment, CrashLoopBackOff detection, fleet monitoring |
| DevOps automation | Remediation action routing, deployment gate enforcement |
| Python engineering | Dataclasses, enums, clean domain modelling, property accessors |
| System reliability | Availability thresholds, resource pressure detection, production safeguards |
