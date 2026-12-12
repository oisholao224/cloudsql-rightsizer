from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from rightsizer.config import Policy, Pricing
from rightsizer.metrics import CsvSource, Sample
from rightsizer.sizing import parse_tier, percentile, recommend, valid_vcpu

CFG = Path(__file__).resolve().parent.parent / "config"
POLICY = Policy.load(CFG / "policy.yaml")


def series(cpu: float, mem: float, days: float = 14, step_min: int = 60) -> list[Sample]:
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    n = int(days * 24 * 60 / step_min) + 1
    return [Sample(t0 + timedelta(minutes=step_min * i), cpu, mem, 50) for i in range(n)]


def test_parse_tier_roundtrip():
    assert parse_tier("db-custom-4-15360") == (4, 15360)
    with pytest.raises(ValueError):
        parse_tier("db-f1-micro")


def test_percentile_interpolates():
    assert percentile([0, 10], 0.5) == 5
    assert percentile([1, 2, 3, 4, 5], 0.95) == pytest.approx(4.8)


@pytest.mark.parametrize("n,expected", [(0, 1), (1, 1), (3, 4), (5, 6), (200, 96)])
def test_valid_vcpu_rules(n, expected):
    assert valid_vcpu(n, POLICY) == expected


def test_hot_instance_upsizes():
    rec = recommend("db-custom-2-7680", series(cpu=0.90, mem=0.92), POLICY)
    assert rec.action == "upsize"
    vcpu, mem = parse_tier(rec.recommended_tier)
    assert vcpu >= 4 and mem > 7680
    assert rec.projected_cpu_p <= POLICY.target_cpu_p95 + 1e-9


def test_idle_instance_downsizes_with_enough_history():
    rec = recommend("db-custom-8-30720", series(cpu=0.10, mem=0.30), POLICY)
    assert rec.action == "downsize"
    vcpu, _ = parse_tier(rec.recommended_tier)
    assert vcpu < 8


def test_downsize_is_held_on_thin_evidence():
    rec = recommend("db-custom-8-30720", series(cpu=0.10, mem=0.30, days=3), POLICY)
    assert rec.action == "hold"
    assert rec.recommended_tier == "db-custom-8-30720"


def test_memory_ratio_forces_more_vcpu():
    # 1 vCPU with a huge memory requirement must gain vCPUs to stay within 6.5 GB/vCPU.
    rec = recommend("db-custom-1-6656", series(cpu=0.10, mem=0.99), POLICY)
    vcpu, mem = parse_tier(rec.recommended_tier)
    assert mem <= vcpu * POLICY.max_gb_per_vcpu * 1024


def test_well_sized_instance_keeps():
    rec = recommend("db-custom-4-15360", series(cpu=0.55, mem=0.78), POLICY)
    assert rec.action == "keep"


def test_sample_csv_loads():
    samples = CsvSource(Path(__file__).resolve().parent.parent / "examples/metrics_sample.csv").samples()
    assert len(samples) > 1000


def test_pricing_ha_doubles():
    p = Pricing.load(CFG / "pricing.yaml")
    assert p.monthly(2, 7680, ha=True) == pytest.approx(2 * p.monthly(2, 7680, ha=False), abs=0.02)
