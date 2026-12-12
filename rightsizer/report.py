"""Render a recommendation as Markdown, JSON, a values.yaml snippet, or change-request text."""

from __future__ import annotations

import json
from dataclasses import asdict

from .config import Pricing
from .sizing import Recommendation, parse_tier


def cost_delta(rec: Recommendation, pricing: Pricing, ha: bool) -> tuple[float, float]:
    before = pricing.monthly(*parse_tier(rec.current_tier), ha=ha)
    after = pricing.monthly(*parse_tier(rec.recommended_tier), ha=ha)
    return before, after


def markdown(instance: str, rec: Recommendation, pricing: Pricing, ha: bool) -> str:
    o = rec.observed
    before, after = cost_delta(rec, pricing, ha)
    delta = after - before
    return "\n".join(
        [
            f"## Right-sizing: `{instance}`",
            "",
            f"**Action:** `{rec.action.upper()}`  ",
            f"**Tier:** `{rec.current_tier}` → `{rec.recommended_tier}`  ",
            f"**Window:** {o.days} days, {o.samples} samples",
            "",
            "| Metric | p95 | Max | Projected p95 |",
            "|---|---:|---:|---:|",
            f"| CPU | {o.cpu_p:.1%} | {o.cpu_max:.1%} | {rec.projected_cpu_p:.1%} |",
            f"| Memory | {o.mem_p:.1%} | {o.mem_max:.1%} | {rec.projected_mem_p:.1%} |",
            f"| Connections | {o.conn_p:.0f} | {o.conn_max} | n/a |",
            "",
            (
                f"**Estimated monthly cost** ({'HA' if ha else 'zonal'}): "
                f"{pricing.currency} {before:,.2f} → {after:,.2f} ({delta:+,.2f})"
            ),
            "",
            "**Why:**",
            *[f"- {r}" for r in rec.reasons],
        ]
    )


def as_json(instance: str, rec: Recommendation, pricing: Pricing, ha: bool) -> str:
    before, after = cost_delta(rec, pricing, ha)
    payload = {"instance": instance, **asdict(rec), "monthly_cost": {"before": before, "after": after}}
    return json.dumps(payload, indent=2, default=str)


def values_snippet(rec: Recommendation) -> str:
    """Drop-in for gcp-terragrunt-landing-zone live/<env>/values.yaml."""
    return f"cloudsql:\n  tier: {rec.recommended_tier}\n"


def change_request(instance: str, rec: Recommendation, pricing: Pricing, ha: bool) -> str:
    """Plain-text justification for an ITSM change request (e.g. a ServiceNow CHG)."""
    o = rec.observed
    before, after = cost_delta(rec, pricing, ha)
    return (
        f"Short description: {rec.action.title()} Cloud SQL instance {instance} "
        f"from {rec.current_tier} to {rec.recommended_tier}\n\n"
        f"Justification: Over {o.days} days, p95 CPU was {o.cpu_p:.0%} (max {o.cpu_max:.0%}) and "
        f"p95 memory was {o.mem_p:.0%} (max {o.mem_max:.0%}). The new tier projects p95 CPU "
        f"{rec.projected_cpu_p:.0%} and memory {rec.projected_mem_p:.0%}. Estimated monthly cost "
        f"changes from {before:,.2f} to {after:,.2f} {pricing.currency}.\n\n"
        "Implementation: Update the tier in values.yaml, run plan and confirm a single in-place "
        "update of settings.tier, then apply in the approved window. Expect a restart of "
        "roughly 1 to 3 minutes (failover for HA instances).\n\n"
        "Backout: Revert the values.yaml change and apply; the previous tier is restored with "
        "one more restart.\n\n"
        "Validation: Confirm the instance is RUNNABLE, application health checks pass, and "
        "CPU and memory sit inside target bands for 24 hours."
    )
