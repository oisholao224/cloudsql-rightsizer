"""Policy and pricing loaded from YAML — no thresholds or prices are hardcoded."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Policy:
    target_cpu_p95: float          # e.g. 0.60 -> size so p95 CPU lands at/below 60%
    target_mem_p95: float          # e.g. 0.75
    min_vcpu: int
    max_vcpu: int
    min_gb_per_vcpu: float         # Cloud SQL custom-machine constraints
    max_gb_per_vcpu: float
    mem_step_mb: int
    downsize_requires_days: int    # don't shrink on thin evidence
    percentile: float              # which percentile drives sizing (0.95)
    min_change_pct: float          # ignore memory-only changes smaller than this

    @classmethod
    def load(cls, path: str | Path) -> Policy:
        data = yaml.safe_load(Path(path).read_text())
        return cls(**data["policy"])


@dataclass(frozen=True)
class Pricing:
    currency: str
    vcpu_hour: float
    gb_ram_hour: float
    ha_multiplier: float
    hours_per_month: float

    @classmethod
    def load(cls, path: str | Path) -> Pricing:
        data = yaml.safe_load(Path(path).read_text())
        return cls(**data["pricing"])

    def monthly(self, vcpu: int, mem_mb: int, ha: bool) -> float:
        hourly = vcpu * self.vcpu_hour + (mem_mb / 1024) * self.gb_ram_hour
        return round(hourly * self.hours_per_month * (self.ha_multiplier if ha else 1.0), 2)
