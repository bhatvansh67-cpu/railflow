"""Operational KPI computation for RailLink AI dashboards.

These helpers are intentionally free of database/ORM imports so they can be
unit-tested in isolation and reused by any caller that holds request, plan or
execution records (SQLAlchemy models or plain dicts).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

# Statuses that mean the request cleared officer review and moved into
# publication / field execution.
APPROVED_STATUSES = frozenset({
    "APPROVED",
    "PUBLISHED",
    "SANCTIONED",
    "IN_POSITION",
    "BLOCK_ACTIVE",
    "RELEASED",
    "COMPLETED",
})
REJECTED_STATUSES = frozenset({"REJECTED", "REPLANNING"})
FAILED_STATUSES = frozenset({"FAILED"})

RISK_BANDS = ("low", "medium", "high")


def _field(obj: Any, name: str, default: Any = None) -> Any:
    """Read ``name`` from a mapping or an attribute-style object."""
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _ratio(numerator: float, denominator: float) -> float:
    return round(numerator / denominator, 3) if denominator else 0.0


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 2) if values else 0.0


def risk_band(risk_score: Any) -> str:
    """Classify a 0-100 risk score into ``low`` / ``medium`` / ``high``.

    Returns ``"unknown"`` when the score is missing or not numeric.
    """
    try:
        score = float(risk_score)
    except (TypeError, ValueError):
        return "unknown"
    if score < 35:
        return "low"
    if score < 65:
        return "medium"
    return "high"


def latest_plans_by_request(plans: Any) -> dict[Any, Any]:
    """Return the highest-version plan for each ``request_id``."""
    latest: dict[Any, Any] = {}
    for plan in plans:
        request_id = _field(plan, "request_id")
        version = _field(plan, "version", 0) or 0
        current = latest.get(request_id)
        if current is None or version > (_field(current, "version", 0) or 0):
            latest[request_id] = plan
    return latest


def _affected_train_count(plan: Any) -> int:
    affected = _field(plan, "affected_trains") or []
    if isinstance(affected, (list, tuple, set)):
        return len(affected)
    if isinstance(affected, (int, float)):
        return int(affected)
    return 0


def _execution_minutes(execution: Any) -> float | None:
    start = _field(execution, "block_active_at")
    end = _field(execution, "released_at") or _field(execution, "completed_at")
    if not start or not end:
        return None
    try:
        return max(0.0, (end - start).total_seconds() / 60.0)
    except (TypeError, AttributeError):
        return None


def compute_operational_insights(requests: Any, plans: Any, executions: Any = ()) -> dict:
    """Aggregate approval, replanning, risk and field-execution KPIs.

    Args:
        requests: MaintenanceRequest-like records with ``status``.
        plans: BlockPlan-like records with ``request_id``, ``version``,
            ``risk_score``, ``confidence``, ``estimated_delay_minutes`` and
            ``affected_trains``.
        executions: Optional BlockExecution-like records with ``status`` and
            execution timestamps.

    Returns:
        A JSON-serialisable dict of KPIs.
    """
    requests = list(requests)
    plans = list(plans)
    executions = list(executions)

    status_counts = Counter((_field(r, "status") or "UNKNOWN") for r in requests)
    approved = sum(status_counts[s] for s in APPROVED_STATUSES)
    rejected = sum(status_counts[s] for s in REJECTED_STATUSES)
    failed = sum(status_counts[s] for s in FAILED_STATUSES)

    latest = latest_plans_by_request(plans)
    versions = [(_field(p, "version", 0) or 0) for p in latest.values()]
    replanned = len([v for v in versions if v > 1])

    latest_plans = list(latest.values())
    risk_scores = [float(_field(p, "risk_score", 0) or 0) for p in latest_plans]
    confidences = [float(_field(p, "confidence", 0) or 0) for p in latest_plans]
    delays = [float(_field(p, "estimated_delay_minutes", 0) or 0) for p in latest_plans]

    risk_breakdown = {band: 0 for band in RISK_BANDS}
    for score in risk_scores:
        risk_breakdown[risk_band(score)] += 1

    exec_status_counts = Counter((_field(e, "status") or "UNKNOWN") for e in executions)
    completed_executions = exec_status_counts["COMPLETED"]
    active_blocks = exec_status_counts["BLOCK_ACTIVE"]
    durations = [m for m in (_execution_minutes(e) for e in executions) if m is not None]

    return {
        "total_requests": len(requests),
        "approved_requests": approved,
        "rejected_requests": rejected,
        "failed_requests": failed,
        "approval_rate": _ratio(approved, approved + rejected),
        "status_counts": dict(sorted(status_counts.items())),
        "plans": {
            "total_plan_versions": len(plans),
            "requests_with_plans": len(latest),
            "replanned_requests": replanned,
            "replan_rate": _ratio(replanned, len(latest)),
            "average_plan_versions": _mean([float(v) for v in versions]),
            "average_risk_score": _mean(risk_scores),
            "average_confidence": _mean(confidences),
            "average_estimated_delay_minutes": _mean(delays),
            "total_estimated_delay_minutes": round(sum(delays), 2),
            "total_affected_trains": sum(_affected_train_count(p) for p in latest_plans),
            "risk_breakdown": risk_breakdown,
        },
        "execution": {
            "total_executions": len(executions),
            "active_blocks": active_blocks,
            "completed_blocks": completed_executions,
            "execution_completion_rate": _ratio(completed_executions, len(executions)),
            "average_block_duration_minutes": _mean(durations),
        },
    }
