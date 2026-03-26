"""
Container Health Monitor
Demonstrates: Kubernetes pod/deployment health assessment, alert routing,
and remediation signal generation — Sanderson DevOps Engineer POC.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class PodPhase(Enum):
    PENDING = "Pending"
    RUNNING = "Running"
    SUCCEEDED = "Succeeded"
    FAILED = "Failed"
    UNKNOWN = "Unknown"
    CRASH_LOOP_BACK_OFF = "CrashLoopBackOff"


class DeploymentHealth(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"       # partial availability
    UNAVAILABLE = "unavailable" # below minimum replicas
    CRITICAL = "critical"       # crash looping or stuck


class RemediationAction(Enum):
    NONE = "none"
    RESTART_PODS = "restart_pods"
    SCALE_UP = "scale_up"
    ROLLBACK = "rollback"
    DRAIN_NODE = "drain_node"
    PAGE_ONCALL = "page_oncall"


@dataclass
class PodStatus:
    pod_name: str
    namespace: str
    phase: PodPhase
    restart_count: int = 0
    cpu_millicores: int = 0
    memory_mb: int = 0
    ready: bool = False
    node_name: str = ""

    def is_crash_looping(self) -> bool:
        return self.phase == PodPhase.CRASH_LOOP_BACK_OFF or self.restart_count >= 5


@dataclass
class DeploymentSnapshot:
    deployment_name: str
    namespace: str
    desired_replicas: int
    ready_replicas: int
    available_replicas: int
    pods: list[PodStatus] = field(default_factory=list)
    image_tag: str = ""

    @property
    def availability_pct(self) -> float:
        if self.desired_replicas == 0:
            return 100.0
        return self.ready_replicas / self.desired_replicas * 100

    def crash_looping_pods(self) -> list[str]:
        return [p.pod_name for p in self.pods if p.is_crash_looping()]


@dataclass
class HealthAssessment:
    deployment_name: str
    health: DeploymentHealth
    remediation: RemediationAction
    findings: list[str]
    alert_severity: str     # "none" | "warning" | "critical"

    def to_dict(self) -> dict:
        return {
            "deployment_name": self.deployment_name,
            "health": self.health.value,
            "remediation": self.remediation.value,
            "findings": self.findings,
            "alert_severity": self.alert_severity,
        }


class ContainerHealthMonitor:
    """
    Monitors Kubernetes workload health:
    - Deployment availability assessment (desired vs ready replicas)
    - CrashLoopBackOff detection and rollback signals
    - Resource pressure detection (CPU/memory limits)
    - Remediation action recommendations
    - Fleet-wide health summary
    """

    CRASH_LOOP_THRESHOLD = 5        # restarts before declaring crash loop
    MIN_AVAILABILITY_PCT = 50.0     # below this → UNAVAILABLE
    DEGRADED_AVAILABILITY_PCT = 80.0

    CPU_WARN_MILLICORES = 800       # out of typical 1000m limit
    MEMORY_WARN_MB = 400            # out of typical 512MB limit

    def __init__(self):
        self._history: list[HealthAssessment] = []

    def assess(self, snapshot: DeploymentSnapshot) -> HealthAssessment:
        findings: list[str] = []
        crash_looping = snapshot.crash_looping_pods()

        # Crash loop detection
        if crash_looping:
            findings.append(
                f"{len(crash_looping)} pod(s) crash-looping: {crash_looping}."
            )
            assessment = HealthAssessment(
                deployment_name=snapshot.deployment_name,
                health=DeploymentHealth.CRITICAL,
                remediation=RemediationAction.ROLLBACK,
                findings=findings,
                alert_severity="critical",
            )
            self._history.append(assessment)
            return assessment

        # Availability checks
        avail = snapshot.availability_pct
        if avail < self.MIN_AVAILABILITY_PCT:
            findings.append(
                f"Availability {avail:.0f}% below minimum {self.MIN_AVAILABILITY_PCT}% "
                f"({snapshot.ready_replicas}/{snapshot.desired_replicas} replicas ready)."
            )
            health = DeploymentHealth.UNAVAILABLE
            remediation = RemediationAction.PAGE_ONCALL
            severity = "critical"
        elif avail < self.DEGRADED_AVAILABILITY_PCT:
            findings.append(
                f"Partial availability: {avail:.0f}% "
                f"({snapshot.ready_replicas}/{snapshot.desired_replicas} replicas ready)."
            )
            health = DeploymentHealth.DEGRADED
            remediation = RemediationAction.SCALE_UP
            severity = "warning"
        else:
            health = DeploymentHealth.HEALTHY
            remediation = RemediationAction.NONE
            severity = "none"

        # Resource pressure
        high_cpu = [p for p in snapshot.pods if p.cpu_millicores >= self.CPU_WARN_MILLICORES]
        high_mem = [p for p in snapshot.pods if p.memory_mb >= self.MEMORY_WARN_MB]

        if high_cpu:
            findings.append(f"{len(high_cpu)} pod(s) at high CPU utilisation (≥{self.CPU_WARN_MILLICORES}m).")
            if severity == "none":
                severity = "warning"
        if high_mem:
            findings.append(f"{len(high_mem)} pod(s) at high memory utilisation (≥{self.MEMORY_WARN_MB}MB).")
            if severity == "none":
                severity = "warning"

        # Pending pods
        pending = [p for p in snapshot.pods if p.phase == PodPhase.PENDING]
        if pending:
            findings.append(f"{len(pending)} pod(s) stuck in Pending — possible node pressure.")
            if remediation == RemediationAction.NONE:
                remediation = RemediationAction.SCALE_UP

        if not findings:
            findings.append(f"All {snapshot.desired_replicas} replicas healthy.")

        result = HealthAssessment(
            deployment_name=snapshot.deployment_name,
            health=health,
            remediation=remediation,
            findings=findings,
            alert_severity=severity,
        )
        self._history.append(result)
        return result

    def fleet_summary(self) -> dict:
        if not self._history:
            return {"total_assessments": 0, "critical_count": 0, "healthy_count": 0}
        total = len(self._history)
        return {
            "total_assessments": total,
            "healthy_count": sum(1 for h in self._history if h.health == DeploymentHealth.HEALTHY),
            "degraded_count": sum(1 for h in self._history if h.health == DeploymentHealth.DEGRADED),
            "critical_count": sum(1 for h in self._history if h.health == DeploymentHealth.CRITICAL),
            "rollback_recommended": sum(1 for h in self._history if h.remediation == RemediationAction.ROLLBACK),
        }
