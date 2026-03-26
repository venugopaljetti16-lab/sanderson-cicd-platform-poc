"""
CI/CD Pipeline Orchestrator
Demonstrates: pipeline stage execution, gate enforcement,
rollback decisions, and deployment tracking — Sanderson DevOps Engineer POC.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class StageStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    ROLLED_BACK = "rolled_back"


class DeploymentEnvironment(Enum):
    DEV = "dev"
    STAGING = "staging"
    PRODUCTION = "production"


class GateDecision(Enum):
    PROCEED = "proceed"
    BLOCK = "block"
    WARN_PROCEED = "warn_proceed"   # proceed with warning


@dataclass
class PipelineStage:
    stage_name: str
    required: bool = True
    status: StageStatus = StageStatus.PENDING
    duration_seconds: float = 0.0
    exit_code: int = 0
    output_summary: str = ""

    def passed(self) -> bool:
        return self.status == StageStatus.PASSED

    def failed(self) -> bool:
        return self.status == StageStatus.FAILED


@dataclass
class DeploymentGate:
    """Quality gate that must pass before promoting to next environment."""
    gate_name: str
    environment: DeploymentEnvironment
    test_pass_rate: float           # 0.0–1.0
    coverage_pct: float             # 0–100
    security_scan_passed: bool
    performance_regression_pct: float  # % regression from baseline (0 = no regression)

    MIN_TEST_PASS_RATE = 0.95
    MIN_COVERAGE_PCT = 70.0
    MAX_PERF_REGRESSION_PCT = 10.0


@dataclass
class GateEvaluation:
    gate_name: str
    environment: DeploymentEnvironment
    decision: GateDecision
    blockers: list[str]
    warnings: list[str]

    def to_dict(self) -> dict:
        return {
            "gate_name": self.gate_name,
            "environment": self.environment.value,
            "decision": self.decision.value,
            "blockers": self.blockers,
            "warnings": self.warnings,
        }


@dataclass
class PipelineRun:
    run_id: str
    pipeline_name: str
    branch: str
    environment: DeploymentEnvironment
    stages: list[PipelineStage] = field(default_factory=list)
    rolled_back: bool = False

    def overall_status(self) -> StageStatus:
        if self.rolled_back:
            return StageStatus.ROLLED_BACK
        if any(s.failed() for s in self.stages if s.required):
            return StageStatus.FAILED
        if all(s.passed() or s.status == StageStatus.SKIPPED for s in self.stages if s.required):
            return StageStatus.PASSED
        return StageStatus.RUNNING

    def failed_stages(self) -> list[str]:
        return [s.stage_name for s in self.stages if s.failed()]

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "pipeline_name": self.pipeline_name,
            "branch": self.branch,
            "environment": self.environment.value,
            "overall_status": self.overall_status().value,
            "stage_count": len(self.stages),
            "failed_stages": self.failed_stages(),
            "rolled_back": self.rolled_back,
        }


class PipelineOrchestrator:
    """
    Orchestrates CI/CD pipeline execution:
    - Stage-by-stage execution with required/optional gates
    - Deployment quality gate evaluation (test pass rate, coverage, security, performance)
    - Rollback trigger logic
    - Pipeline run history and metrics
    """

    def __init__(self):
        self._runs: list[PipelineRun] = []

    def evaluate_gate(self, gate: DeploymentGate) -> GateEvaluation:
        """Evaluate whether a deployment gate should proceed, warn, or block."""
        blockers: list[str] = []
        warnings: list[str] = []

        if gate.test_pass_rate < DeploymentGate.MIN_TEST_PASS_RATE:
            blockers.append(
                f"Test pass rate {gate.test_pass_rate:.1%} below minimum {DeploymentGate.MIN_TEST_PASS_RATE:.1%}."
            )

        if gate.coverage_pct < DeploymentGate.MIN_COVERAGE_PCT:
            if gate.coverage_pct < DeploymentGate.MIN_COVERAGE_PCT - 10:
                blockers.append(
                    f"Coverage {gate.coverage_pct:.1f}% critically below minimum {DeploymentGate.MIN_COVERAGE_PCT}%."
                )
            else:
                warnings.append(
                    f"Coverage {gate.coverage_pct:.1f}% below minimum {DeploymentGate.MIN_COVERAGE_PCT}% — marginal."
                )

        if not gate.security_scan_passed:
            blockers.append("Security scan failed — deployment blocked until vulnerabilities resolved.")

        if gate.performance_regression_pct > DeploymentGate.MAX_PERF_REGRESSION_PCT:
            blockers.append(
                f"Performance regression {gate.performance_regression_pct:.1f}% exceeds max {DeploymentGate.MAX_PERF_REGRESSION_PCT}%."
            )
        elif gate.performance_regression_pct > 5.0:
            warnings.append(
                f"Performance regression {gate.performance_regression_pct:.1f}% — investigate before production."
            )

        # Production requires no blockers AND no warnings
        if gate.environment == DeploymentEnvironment.PRODUCTION and warnings and not blockers:
            decision = GateDecision.WARN_PROCEED
        elif blockers:
            decision = GateDecision.BLOCK
        else:
            decision = GateDecision.PROCEED

        return GateEvaluation(
            gate_name=gate.gate_name,
            environment=gate.environment,
            decision=decision,
            blockers=blockers,
            warnings=warnings,
        )

    def should_rollback(self, run: PipelineRun) -> bool:
        """Determine if a run should be rolled back based on stage failures."""
        if run.environment == DeploymentEnvironment.PRODUCTION:
            return any(s.failed() and s.required for s in run.stages)
        # For non-prod, only rollback if the deployment stage itself failed
        deploy_stages = [s for s in run.stages if "deploy" in s.stage_name.lower()]
        return any(s.failed() for s in deploy_stages)

    def record(self, run: PipelineRun) -> None:
        self._runs.append(run)

    def metrics(self) -> dict:
        total = len(self._runs)
        if total == 0:
            return {"total_runs": 0, "success_rate_pct": 100.0}
        passed = sum(1 for r in self._runs if r.overall_status() == StageStatus.PASSED)
        rolled_back = sum(1 for r in self._runs if r.rolled_back)
        prod_runs = [r for r in self._runs if r.environment == DeploymentEnvironment.PRODUCTION]
        prod_success = sum(1 for r in prod_runs if r.overall_status() == StageStatus.PASSED)
        return {
            "total_runs": total,
            "success_rate_pct": round(passed / total * 100, 1),
            "rollback_count": rolled_back,
            "prod_runs": len(prod_runs),
            "prod_success_rate_pct": round(prod_success / max(1, len(prod_runs)) * 100, 1),
        }
