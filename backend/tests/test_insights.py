"""Unit tests for app.services.insights (stdlib unittest, no DB required)."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.insights import (  # noqa: E402
    compute_operational_insights,
    latest_plans_by_request,
    risk_band,
)


def req(status):
    return SimpleNamespace(status=status)


def plan(request_id, version, risk=20.0, confidence=80.0, delay=10.0, affected=None):
    return SimpleNamespace(
        request_id=request_id,
        version=version,
        risk_score=risk,
        confidence=confidence,
        estimated_delay_minutes=delay,
        affected_trains=affected if affected is not None else [],
    )


def execution(status, start=None, end=None):
    return SimpleNamespace(
        status=status,
        block_active_at=start,
        released_at=end,
        completed_at=None,
    )


class RiskBandTests(unittest.TestCase):
    def test_band_boundaries(self):
        self.assertEqual(risk_band(0), "low")
        self.assertEqual(risk_band(34.9), "low")
        self.assertEqual(risk_band(35), "medium")
        self.assertEqual(risk_band(64.99), "medium")
        self.assertEqual(risk_band(65), "high")
        self.assertEqual(risk_band(100), "high")

    def test_invalid_score_is_unknown(self):
        self.assertEqual(risk_band(None), "unknown")
        self.assertEqual(risk_band("not-a-number"), "unknown")


class LatestPlanTests(unittest.TestCase):
    def test_picks_highest_version_per_request(self):
        plans = [plan(1, 1), plan(1, 3), plan(1, 2), plan(2, 1)]
        latest = latest_plans_by_request(plans)
        self.assertEqual(set(latest), {1, 2})
        self.assertEqual(latest[1].version, 3)
        self.assertEqual(latest[2].version, 1)

    def test_supports_dict_records(self):
        plans = [{"request_id": 5, "version": 2}, {"request_id": 5, "version": 1}]
        self.assertEqual(latest_plans_by_request(plans)[5]["version"], 2)


class ComputeInsightsTests(unittest.TestCase):
    def test_empty_inputs_return_zeroed_report(self):
        result = compute_operational_insights([], [])
        self.assertEqual(result["total_requests"], 0)
        self.assertEqual(result["approval_rate"], 0.0)
        self.assertEqual(result["plans"]["total_plan_versions"], 0)
        self.assertEqual(result["plans"]["risk_breakdown"], {"low": 0, "medium": 0, "high": 0})
        self.assertEqual(result["execution"]["total_executions"], 0)

    def test_approval_counts_and_rate(self):
        requests = [req("APPROVED"), req("PUBLISHED"), req("COMPLETED"),
                    req("REJECTED"), req("REPLANNING"), req("PENDING"), req("FAILED")]
        result = compute_operational_insights(requests, [])
        self.assertEqual(result["approved_requests"], 3)
        self.assertEqual(result["rejected_requests"], 2)
        self.assertEqual(result["failed_requests"], 1)
        self.assertEqual(result["approval_rate"], 0.6)
        self.assertEqual(result["status_counts"]["PENDING"], 1)

    def test_plan_metrics_use_latest_versions_only(self):
        plans = [
            plan(1, 1, risk=90, confidence=10, delay=100, affected=["a", "b", "c"]),
            plan(1, 2, risk=20, confidence=90, delay=10, affected=["a"]),
            plan(2, 1, risk=80, confidence=70, delay=30, affected=["b", "c"]),
            plan(3, 1, risk=50, confidence=80, delay=0, affected=[]),
        ]
        result = compute_operational_insights([], plans)
        p = result["plans"]
        self.assertEqual(p["total_plan_versions"], 4)
        self.assertEqual(p["requests_with_plans"], 3)
        self.assertEqual(p["replanned_requests"], 1)
        self.assertEqual(p["replan_rate"], 0.333)
        self.assertEqual(p["average_plan_versions"], 1.33)
        self.assertEqual(p["average_risk_score"], 50.0)
        self.assertEqual(p["average_confidence"], 80.0)
        self.assertEqual(p["total_estimated_delay_minutes"], 40.0)
        self.assertEqual(p["total_affected_trains"], 3)
        self.assertEqual(p["risk_breakdown"], {"low": 1, "medium": 1, "high": 1})

    def test_execution_metrics(self):
        t0 = datetime(2026, 9, 4, 10, 0, 0)
        executions = [
            execution("COMPLETED", t0, t0 + timedelta(minutes=90)),
            execution("COMPLETED", t0, t0 + timedelta(minutes=150)),
            execution("BLOCK_ACTIVE", t0, None),
        ]
        result = compute_operational_insights([], [], executions)
        e = result["execution"]
        self.assertEqual(e["total_executions"], 3)
        self.assertEqual(e["completed_blocks"], 2)
        self.assertEqual(e["active_blocks"], 1)
        self.assertEqual(e["execution_completion_rate"], 0.667)
        self.assertEqual(e["average_block_duration_minutes"], 120.0)

    def test_accepts_plain_dict_records(self):
        requests = [{"status": "APPROVED"}]
        plans = [{"request_id": 1, "version": 2, "risk_score": 70, "confidence": 60,
                  "estimated_delay_minutes": 15, "affected_trains": ["t1"]}]
        result = compute_operational_insights(requests, plans, [{"status": "COMPLETED"}])
        self.assertEqual(result["approval_rate"], 1.0)
        self.assertEqual(result["plans"]["replanned_requests"], 1)
        self.assertEqual(result["plans"]["risk_breakdown"]["high"], 1)
        self.assertEqual(result["execution"]["execution_completion_rate"], 1.0)


if __name__ == "__main__":
    unittest.main()
