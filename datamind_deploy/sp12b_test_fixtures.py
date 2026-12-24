"""Test-only setup: materialize historical samples in source SQLite then collect each.
No production imports; fixture values are deliberately fixed for regression comparability.
"""
from datetime import date, datetime, timedelta, timezone

_NULL_COUNTS = (18,20,19,21,18,20,19,22,20,19,21,20,18,21)
_TZ = timezone(timedelta(hours=7))


def warm_history(service, monitor_id, first_period, seed_partition, *, volume=False):
    """Seed prior periods via the caller's real SQLite fixture and run scheduler."""
    first = date.fromisoformat(first_period)
    for i, nulls in enumerate(_NULL_COUNTS):
        period = first - timedelta(days=len(_NULL_COUNTS) - i)
        n = (1000,1020,990,1010,995,1005,1015,985,1000,1010,990,1005,1000,1010)[i] if volume else 1000
        seed_partition(period.isoformat(), nulls, n)
        execution = datetime.combine(period+timedelta(days=1), datetime.min.time(), _TZ).replace(hour=12)
        result = service.scheduler.run_single_monitor(monitor_id, trigger_type="backfill", observed_for=period.isoformat(), force_rerun=True, now_dt=execution)
        if result["status"] not in ("INSUFFICIENT_DATA", "PASS"):
            raise AssertionError(f"Unexpected warmup {monitor_id}: {result['status']}")
