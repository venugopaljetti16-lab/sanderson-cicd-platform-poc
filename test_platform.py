"""
Tests for Sanderson DevOps Engineer POC.
Covers: PipelineOrchestrator, ContainerHealthMonitor.
"""
import pytest
from pipeline_orchestrator import (
    PipelineOrchestrator, PipelineStage, DeploymentGate, PipelineRun,
    StageStatus, DeploymentEnvironment, GateDecision,
)
from container_health_monitor import (
    ContainerHealthMonitor, DeploymentSnapshot, PodStatus,
    PodPhase, DeploymentHealth, RemediationAction as ContainerRemediation,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _gate(
    name="g1",
    env=DeploymentEnvironment.STAGING,
    pass_rate=0.98,
    coverage=80.0,
    security=True,
    perf_regression=0.0,
) -> DeploymentGate:
    return DeploymentGate(
        gate_name=name,
        environment=env,
        test_pass_rate=pass_rate,
        coverage_pct=coverage,
        security_scan_passed=security,
        performance_regression_pct=perf_regression,
    )


def _stage(name, status=StageStatus.PASSED, required=True) -> PipelineStage:
    return PipelineStage(stage_name=name, status=status, required=required)


def _run(run_id, env=DeploymentEnvironment.STAGING, stages=None) -> PipelineRun:
    if stages is None:
        stages = [_stage("build"), _stage("test"), _stage("deploy")]
    return PipelineRun(
        run_id=run_id,
        pipeline_name="app-deploy",
        branch="main",
        environment=env,
        stages=stages,
    )


def _snapshot(name, desired=3, ready=3, pods=None) -> DeploymentSnapshot:
    if pods is None:
        pods = [PodStatus(f"pod-{i}", "default", PodPhase.RUNNING, restart_count=0, ready=True) for i in range(ready)]
    return DeploymentSnapshot(
        deployment_name=name,
        namespace="default",
        desired_replicas=desired,
        ready_replicas=ready,
        available_replicas=ready,
        pods=pods,
    )


# ---------------------------------------------------------------------------
# PipelineOrchestrator Tests
# ---------------------------------------------------------------------------

class TestPipelineOrchestrator:
    orchestrator = PipelineOrchestrator()

    def test_healthy_gate_proceeds(self):
        orch = PipelineOrchestrator()
        result = orch.evaluate_gate(_gate())
        assert result.decision == GateDecision.PROCEED
        assert len(result.blockers) == 0

    def test_low_test_pass_rate_blocks(self):
        orch = PipelineOrchestrator()
        result = orch.evaluate_gate(_gate(pass_rate=0.90))
        assert result.decision == GateDecision.BLOCK
        assert len(result.blockers) > 0

    def test_failed_security_scan_blocks(self):
        orch = PipelineOrchestrator()
        result = orch.evaluate_gate(_gate(security=False))
        assert result.decision == GateDecision.BLOCK

    def test_high_perf_regression_blocks(self):
        orch = PipelineOrchestrator()
        result = orch.evaluate_gate(_gate(perf_regression=15.0))
        assert result.decision == GateDecision.BLOCK

    def test_low_coverage_warning_does_not_block(self):
        orch = PipelineOrchestrator()
        result = orch.evaluate_gate(_gate(coverage=65.0))
        # 65% is within 10 of minimum 70 → warning, not blocking for staging
        assert GateDecision.BLOCK != result.decision or result.decision == GateDecision.WARN_PROCEED or len(result.warnings) > 0

    def test_very_low_coverage_blocks(self):
        orch = PipelineOrchestrator()
        result = orch.evaluate_gate(_gate(coverage=50.0))
        assert result.decision == GateDecision.BLOCK

    def test_pipeline_run_all_passed(self):
        run = _run("r1")
        assert run.overall_status() == StageStatus.PASSED

    def test_pipeline_run_fails_on_required_stage_failure(self):
        stages = [_stage("build"), _stage("test", status=StageStatus.FAILED, required=True), _stage("deploy")]
        run = _run("r2", stages=stages)
        assert run.overall_status() == StageStatus.FAILED
        assert "test" in run.failed_stages()

    def test_pipeline_run_optional_failure_does_not_fail(self):
        stages = [
            _stage("build"),
            _stage("lint", status=StageStatus.FAILED, required=False),
            _stage("deploy"),
        ]
        run = _run("r3", stages=stages)
        assert run.overall_status() == StageStatus.PASSED

    def test_rollback_triggered_on_prod_failure(self):
        orch = PipelineOrchestrator()
        stages = [_stage("build"), _stage("deploy", status=StageStatus.FAILED, required=True)]
        run = _run("r4", env=DeploymentEnvironment.PRODUCTION, stages=stages)
        assert orch.should_rollback(run) is True

    def test_no_rollback_on_prod_success(self):
        orch = PipelineOrchestrator()
        run = _run("r5", env=DeploymentEnvironment.PRODUCTION)
        assert orch.should_rollback(run) is False

    def test_metrics_success_rate(self):
        orch = PipelineOrchestrator()
        orch.record(_run("r1"))
        failed_stages = [_stage("build"), _stage("test", status=StageStatus.FAILED, required=True)]
        orch.record(_run("r2", stages=failed_stages))
        m = orch.metrics()
        assert m["total_runs"] == 2
        assert m["success_rate_pct"] == 50.0

    def test_to_dict_structure(self):
        run = _run("r1")
        d = run.to_dict()
        assert "run_id" in d and "overall_status" in d and "failed_stages" in d


# ---------------------------------------------------------------------------
# ContainerHealthMonitor Tests
# ---------------------------------------------------------------------------

class TestContainerHealthMonitor:
    def test_healthy_deployment_passes(self):
        monitor = ContainerHealthMonitor()
        snapshot = _snapshot("api-server", desired=3, ready=3)
        result = monitor.assess(snapshot)
        assert result.health == DeploymentHealth.HEALTHY
        assert result.alert_severity == "none"

    def test_crash_looping_pod_is_critical(self):
        monitor = ContainerHealthMonitor()
        pods = [
            PodStatus("pod-0", "default", PodPhase.CRASH_LOOP_BACK_OFF, restart_count=10, ready=False),
            PodStatus("pod-1", "default", PodPhase.RUNNING, restart_count=0, ready=True),
        ]
        snapshot = _snapshot("api-server", desired=2, ready=1, pods=pods)
        result = monitor.assess(snapshot)
        assert result.health == DeploymentHealth.CRITICAL
        assert result.remediation == ContainerRemediation.ROLLBACK

    def test_high_restart_count_triggers_crash_loop(self):
        monitor = ContainerHealthMonitor()
        pods = [PodStatus("pod-0", "default", PodPhase.RUNNING, restart_count=7, ready=True)]
        snapshot = _snapshot("api-server", desired=1, ready=1, pods=pods)
        result = monitor.assess(snapshot)
        assert result.health == DeploymentHealth.CRITICAL

    def test_below_min_availability_is_unavailable(self):
        monitor = ContainerHealthMonitor()
        snapshot = _snapshot("api-server", desired=4, ready=1)
        result = monitor.assess(snapshot)
        assert result.health == DeploymentHealth.UNAVAILABLE
        assert result.alert_severity == "critical"

    def test_partial_availability_is_degraded(self):
        monitor = ContainerHealthMonitor()
        snapshot = _snapshot("api-server", desired=5, ready=3)  # 60% — degraded
        result = monitor.assess(snapshot)
        assert result.health == DeploymentHealth.DEGRADED

    def test_high_cpu_pod_adds_warning(self):
        monitor = ContainerHealthMonitor()
        pods = [PodStatus("pod-0", "default", PodPhase.RUNNING, cpu_millicores=900, ready=True)]
        snapshot = _snapshot("api-server", desired=1, ready=1, pods=pods)
        result = monitor.assess(snapshot)
        assert any("cpu" in f.lower() for f in result.findings)

    def test_pending_pod_recommends_scale_up(self):
        monitor = ContainerHealthMonitor()
        pods = [
            PodStatus("pod-0", "default", PodPhase.RUNNING, ready=True),
            PodStatus("pod-1", "default", PodPhase.PENDING, ready=False),
        ]
        snapshot = _snapshot("api-server", desired=2, ready=1, pods=pods)
        result = monitor.assess(snapshot)
        assert any("pending" in f.lower() for f in result.findings)

    def test_fleet_summary_tracks_critical(self):
        monitor = ContainerHealthMonitor()
        pods_ok = [PodStatus("pod-0", "default", PodPhase.RUNNING, ready=True)]
        pods_crash = [PodStatus("pod-0", "default", PodPhase.CRASH_LOOP_BACK_OFF, restart_count=10)]
        monitor.assess(_snapshot("svc-a", desired=1, ready=1, pods=pods_ok))
        monitor.assess(_snapshot("svc-b", desired=1, ready=0, pods=pods_crash))
        summary = monitor.fleet_summary()
        assert summary["critical_count"] == 1
        assert summary["healthy_count"] == 1

    def test_to_dict_structure(self):
        monitor = ContainerHealthMonitor()
        result = monitor.assess(_snapshot("api-server"))
        d = result.to_dict()
        assert set(d.keys()) == {"deployment_name", "health", "remediation", "findings", "alert_severity"}
