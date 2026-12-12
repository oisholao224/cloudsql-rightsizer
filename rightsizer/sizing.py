"""Pure sizing logic: no I/O, fully unit-tested."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .config import Policy
from .metrics import Sample

_TIER_RE = re.compile(r"^db-custom-(\d+)-(\d+)$")


def parse_tier(tier: str) -> tuple[int, int]:
    """'db-custom-4-15360' -> (4, 15360)."""
    m = _TIER_RE.match(tier)
    if not m:
        raise ValueError(f"Only db-custom-<vcpu>-<mem_mb> tiers are supported, got {tier!r}")
    return int(m.group(1)), int(m.group(2))


def format_tier(vcpu: int, mem_mb: int) -> str:
    return f"db-custom-{vcpu}-{mem_mb}"


def percentile(values: list[float], pct: float) -> float:
    """Linear-interpolated percentile, pct in [0, 1]."""
    if not values:
        raise ValueError("no samples")
    s = sorted(values)
    k = (len(s) - 1) * pct
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] if lo == hi else s[lo] + (s[hi] - s[lo]) * (k - lo)


def valid_vcpu(n: int, policy: Policy) -> int:
    """Cloud SQL custom machines allow 1 vCPU or an even count."""
    n = max(policy.min_vcpu, min(policy.max_vcpu, n))
    if n > 1 and n % 2:
        n += 1
    return min(n, policy.max_vcpu)


@dataclass
class Observed:
    days: float
    samples: int
    cpu_p: float
    cpu_max: float
    mem_p: float
    mem_max: float
    conn_p: float
    conn_max: int


@dataclass
class Recommendation:
    current_tier: str
    recommended_tier: str
    action: str                 # upsize | downsize | keep | hold
    observed: Observed
    projected_cpu_p: float
    projected_mem_p: float
    reasons: list[str] = field(default_factory=list)


def observe(samples: list[Sample], pct: float) -> Observed:
    span = (samples[-1].ts - samples[0].ts).total_seconds() / 86400 if len(samples) > 1 else 0.0
    cpu = [s.cpu for s in samples]
    mem = [s.mem for s in samples]
    conn = [float(s.connections) for s in samples]
    return Observed(
        days=round(span, 1),
        samples=len(samples),
        cpu_p=percentile(cpu, pct),
        cpu_max=max(cpu),
        mem_p=percentile(mem, pct),
        mem_max=max(mem),
        conn_p=percentile(conn, pct),
        conn_max=int(max(conn)),
    )


def recommend(current_tier: str, samples: list[Sample], policy: Policy) -> Recommendation:
    cur_vcpu, cur_mem = parse_tier(current_tier)
    obs = observe(samples, policy.percentile)
    reasons: list[str] = []

    # CPU: scale vCPU so the observed percentile would sit at the target.
    need_vcpu = valid_vcpu(math.ceil(cur_vcpu * obs.cpu_p / policy.target_cpu_p95 - 1e-9), policy)

    # Memory: scale RAM the same way, rounded up to the allowed step.
    step = policy.mem_step_mb
    need_mem = math.ceil(cur_mem * obs.mem_p / policy.target_mem_p95 / step) * step

    # Memory-per-vCPU limits can force more vCPUs (or more RAM).
    while need_mem > need_vcpu * policy.max_gb_per_vcpu * 1024 and need_vcpu < policy.max_vcpu:
        need_vcpu = valid_vcpu(need_vcpu + 1, policy)
        reasons.append("vCPU raised to satisfy the max GB-per-vCPU ratio")
    floor_mem = math.ceil(need_vcpu * policy.min_gb_per_vcpu * 1024 / step) * step
    ceil_mem = math.floor(need_vcpu * policy.max_gb_per_vcpu * 1024 / step) * step
    need_mem = max(floor_mem, min(need_mem, ceil_mem))

    # Ignore memory-only changes smaller than the policy's noise threshold.
    if need_vcpu == cur_vcpu and abs(need_mem - cur_mem) / cur_mem < policy.min_change_pct:
        need_mem = cur_mem

    rec_tier = format_tier(need_vcpu, need_mem)
    bigger = need_vcpu > cur_vcpu or need_mem > cur_mem
    smaller = need_vcpu < cur_vcpu or need_mem < cur_mem

    if rec_tier == current_tier:
        action = "keep"
        reasons.append("utilization is within target bands")
    elif bigger:
        action = "upsize"
        reasons.append(
            f"p{int(policy.percentile * 100)} CPU {obs.cpu_p:.0%} / memory {obs.mem_p:.0%} "
            f"exceed targets {policy.target_cpu_p95:.0%} / {policy.target_mem_p95:.0%}"
        )
    elif smaller and obs.days < policy.downsize_requires_days:
        action = "hold"
        reasons.append(
            f"downsize indicated but only {obs.days} days observed "
            f"(policy requires {policy.downsize_requires_days})"
        )
        rec_tier = current_tier
        need_vcpu, need_mem = cur_vcpu, cur_mem
    else:
        action = "downsize"
        reasons.append(
            f"p{int(policy.percentile * 100)} CPU {obs.cpu_p:.0%} / memory {obs.mem_p:.0%} "
            f"well under targets; reclaim headroom"
        )

    return Recommendation(
        current_tier=current_tier,
        recommended_tier=rec_tier,
        action=action,
        observed=obs,
        projected_cpu_p=obs.cpu_p * cur_vcpu / need_vcpu,
        projected_mem_p=obs.mem_p * cur_mem / need_mem,
        reasons=reasons,
    )
