"""Command-line entry point.

Examples:
  rightsizer --instance acme-prod-pg --tier db-custom-4-15360 --csv examples/metrics_sample.csv
  rightsizer --project acme-platform-prod --instance acme-prod-pg --tier db-custom-4-15360 --days 14 --ha
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import report
from .config import Policy, Pricing
from .metrics import CsvSource, MonitoringSource
from .sizing import recommend

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="rightsizer", description=__doc__.splitlines()[0])
    p.add_argument("--instance", required=True, help="Cloud SQL instance name")
    p.add_argument("--tier", required=True, help="Current tier, e.g. db-custom-4-15360")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--csv", help="Offline metrics CSV")
    src.add_argument("--project", help="GCP project to query Cloud Monitoring")
    p.add_argument("--days", type=int, default=14, help="Lookback window for Cloud Monitoring")
    p.add_argument("--align-minutes", type=int, default=5)
    p.add_argument("--ha", action="store_true", help="Instance is REGIONAL (HA) for cost math")
    p.add_argument("--policy", default=DEFAULT_CONFIG / "policy.yaml")
    p.add_argument("--pricing", default=DEFAULT_CONFIG / "pricing.yaml")
    p.add_argument(
        "--format", choices=["markdown", "json", "values", "change"], default="markdown"
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    source = (
        CsvSource(args.csv)
        if args.csv
        else MonitoringSource(args.project, args.instance, args.days, args.align_minutes)
    )
    samples = source.samples()
    if len(samples) < 2:
        print("Not enough samples to size from.", file=sys.stderr)
        return 2

    policy, pricing = Policy.load(args.policy), Pricing.load(args.pricing)
    rec = recommend(args.tier, samples, policy)

    render = {
        "markdown": lambda: report.markdown(args.instance, rec, pricing, args.ha),
        "json": lambda: report.as_json(args.instance, rec, pricing, args.ha),
        "values": lambda: report.values_snippet(rec),
        "change": lambda: report.change_request(args.instance, rec, pricing, args.ha),
    }[args.format]
    print(render())
    # Non-zero exit when action is needed lets CI/cron alert on it.
    return 0 if rec.action in ("keep", "hold") else 10


if __name__ == "__main__":
    raise SystemExit(main())
