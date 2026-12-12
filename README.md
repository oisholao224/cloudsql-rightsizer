# cloudsql-rightsizer

[![ci](https://github.com/oisholao224/cloudsql-rightsizer/actions/workflows/ci.yml/badge.svg)](https://github.com/oisholao224/cloudsql-rightsizer/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)

Takes Cloud SQL for PostgreSQL utilization data and produces a **defensible right-sizing decision**: the new tier, projected utilization, monthly cost delta, a `values.yaml` snippet, and the text of a change request ready for change approval.

I built the original version of this workflow to right-size production Cloud SQL fleets across several tenants. Each resize went through an ITSM change, so I needed the evidence, the backout plan, and the cost math in one place. This is a clean-room rewrite.

## What it does

```
Cloud Monitoring (or CSV)  ──►  p95 / max of CPU, memory, connections
                                     │
            policy.yaml  ──────────► sizing engine ──► upsize | downsize | keep | hold
                                     │
           pricing.yaml  ──────────► cost delta
                                     │
                       ┌─────────────┼───────────────┬──────────────────┐
                    Markdown        JSON        values.yaml        change request
```

**Sizing rules** (all configurable in `config/policy.yaml`):
- Size from **p95**, not peak; peak is still reported.
- Target **60% CPU** and **80% memory** at p95. Postgres uses spare RAM as cache, so memory runs hotter by design.
- Respects Cloud SQL custom-machine constraints: 1 or an even number of vCPUs, 0.9 to 6.5 GB per vCPU, and 256 MB steps.
- **Never downsizes on thin evidence.** If there are fewer than 14 days of data, the action is `hold`.
- Ignores memory-only changes under 10%, so a restart isn't spent on noise.
- Exits with code `10` when action is needed, so a scheduled job can alert.

## Quick start

```bash
pip install -e ".[dev]"

# Offline, against the bundled 14-day sample
rightsizer --instance acme-prod-pg --tier db-custom-4-15360 \
  --csv examples/metrics_sample.csv --ha

# Live, against Cloud Monitoring (needs roles/monitoring.viewer)
pip install -e ".[gcp]"
rightsizer --project acme-platform-prod --instance acme-prod-pg \
  --tier db-custom-4-15360 --days 14 --ha --format change
```

Sample output:

```
## Right-sizing: `acme-prod-pg`
**Action:** `DOWNSIZE`
**Tier:** `db-custom-4-15360` → `db-custom-4-11520`
**Window:** 14.0 days, 4032 samples

| Metric | p95 | Max | Projected p95 |
|---|---:|---:|---:|
| CPU | 31.0% | 41.0% | 31.0% |
| Memory | 59.7% | 64.5% | 79.6% |
| Connections | 119 | 133 | n/a |

**Estimated monthly cost** (HA): USD 394.49 → 356.17 (-38.32)
```

## Output formats

| `--format` | Use |
|---|---|
| `markdown` | PR comment or ticket note |
| `json` | Pipe into dashboards or a FinOps tracker |
| `values` | Paste into [gcp-terragrunt-landing-zone](https://github.com/oisholao224/gcp-terragrunt-landing-zone) `live/<env>/values.yaml` |
| `change` | Short description, justification, implementation, backout, and validation sections for a change request |

## Tests

```bash
pytest -q   # 17 tests: tier parsing, percentile math, vCPU/memory constraints, hold logic, CLI
```

> `config/pricing.yaml` contains **sample** prices. Replace them with your region's current rates before you quote numbers.

---
Author: **OpeYemi Ishola** · [Portfolio](https://oisholao224.github.io)
