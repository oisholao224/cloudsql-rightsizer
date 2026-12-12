"""Metric sources. CSV works offline; Cloud Monitoring is used when installed."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import ClassVar, Protocol


@dataclass(frozen=True)
class Sample:
    ts: datetime
    cpu: float          # 0..1
    mem: float          # 0..1
    connections: int


class MetricSource(Protocol):
    def samples(self) -> list[Sample]: ...


class CsvSource:
    """CSV columns: timestamp,cpu_utilization,memory_utilization,connections"""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def samples(self) -> list[Sample]:
        out: list[Sample] = []
        with self.path.open(newline="") as fh:
            for row in csv.DictReader(fh):
                out.append(
                    Sample(
                        ts=datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")),
                        cpu=float(row["cpu_utilization"]),
                        mem=float(row["memory_utilization"]),
                        connections=int(float(row["connections"])),
                    )
                )
        return sorted(out, key=lambda s: s.ts)


class MonitoringSource:
    """Pulls the three series from Cloud Monitoring, aligned to `align_minutes`."""

    METRICS: ClassVar[dict[str, str]] = {
        "cpu": "cloudsql.googleapis.com/database/cpu/utilization",
        "mem": "cloudsql.googleapis.com/database/memory/utilization",
        "connections": "cloudsql.googleapis.com/database/postgresql/num_backends",
    }

    def __init__(self, project: str, instance: str, days: int, align_minutes: int):
        self.project, self.instance = project, instance
        self.days, self.align_minutes = days, align_minutes

    def _series(self, client, metric: str, reducer: str | None) -> dict[datetime, float]:
        from google.cloud import monitoring_v3  # lazy: optional dependency

        now = datetime.now(timezone.utc)
        interval = monitoring_v3.TimeInterval(end_time=now, start_time=now - timedelta(days=self.days))
        aggregation = monitoring_v3.Aggregation(
            alignment_period={"seconds": self.align_minutes * 60},
            per_series_aligner=monitoring_v3.Aggregation.Aligner.ALIGN_MAX,
            cross_series_reducer=getattr(monitoring_v3.Aggregation.Reducer, reducer) if reducer else None,
        )
        flt = (
            f'metric.type="{metric}" AND '
            f'resource.labels.database_id="{self.project}:{self.instance}"'
        )
        points: dict[datetime, float] = {}
        for ts in client.list_time_series(
            request={
                "name": f"projects/{self.project}",
                "filter": flt,
                "interval": interval,
                "aggregation": aggregation,
            }
        ):
            for p in ts.points:
                v = p.value.double_value or p.value.int64_value
                points[p.interval.end_time] = points.get(p.interval.end_time, 0) + v
        return points

    def samples(self) -> list[Sample]:
        from google.cloud import monitoring_v3

        client = monitoring_v3.MetricServiceClient()
        cpu = self._series(client, self.METRICS["cpu"], None)
        mem = self._series(client, self.METRICS["mem"], None)
        conn = self._series(client, self.METRICS["connections"], "REDUCE_SUM")
        return [
            Sample(ts=t, cpu=cpu[t], mem=mem.get(t, 0.0), connections=int(conn.get(t, 0)))
            for t in sorted(cpu)
        ]
