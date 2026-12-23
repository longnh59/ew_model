"""SP-M03 Agent 5 — Strict Stable-Key Parity Auditor (F-55).

NEVER uses zip() or `if idx < len(actual)` that silently hides missing/extra checkpoints.
Detects:
  - Missing checkpoint (first, middle, last)
  - Unexpected / extra checkpoint
  - Duplicate checkpoint key
  - Out-of-order checkpoint sequence
  - Batch identity mismatch
  - Timestamp, status, severity, priority, reason_code mismatches
  - Incident creation, notification creation & delivery confirmation mismatches
"""
from __future__ import annotations

from collections import Counter
from typing import Any


def _cp_key(cp: dict[str, Any]) -> str:
    return (
        f"{cp.get('batch_id', '')}|{cp.get('collected_at', '')}|"
        f"{cp.get('run_id', 'default')}|{cp.get('retry_attempt', 0)}"
    )


def audit_parity(
    expected_checkpoints: list[dict[str, Any]],
    actual_checkpoints: list[dict[str, Any]],
    *,
    expected_operational: dict[str, Any] | None = None,
    actual_operational: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare expected vs actual checkpoint traces and operational outcomes strictly by stable key."""
    issues: list[dict[str, Any]] = []

    if len(expected_checkpoints) != len(actual_checkpoints):
        issues.append({
            "type": "checkpoint_count_mismatch",
            "expected_count": len(expected_checkpoints),
            "actual_count": len(actual_checkpoints),
        })

    exp_keys = [_cp_key(c) for c in expected_checkpoints]
    act_keys = [_cp_key(c) for c in actual_checkpoints]

    # Duplicate key detection on either side
    for side, keys in (("expected", exp_keys), ("actual", act_keys)):
        cnt = Counter(keys)
        for k, v in cnt.items():
            if v > 1:
                issues.append({"type": "duplicate_checkpoint", "side": side, "key": k, "count": v})

    exp_map = {_cp_key(c): c for c in expected_checkpoints}
    act_map = {_cp_key(c): c for c in actual_checkpoints}

    # Missing & unexpected checkpoints (catches missing FIRST, MIDDLE, LAST & EXTRA!)
    for idx, k in enumerate(exp_keys):
        if k not in act_map:
            issues.append({"type": "missing_checkpoint", "expected_index": idx, "key": k})
    for idx, k in enumerate(act_keys):
        if k not in exp_map:
            issues.append({"type": "unexpected_checkpoint", "actual_index": idx, "key": k})

    # Order verification on common keys
    common_exp = [k for k in exp_keys if k in act_map]
    common_act = [k for k in act_keys if k in exp_map]
    # Deduplicate preserving order for sequence check
    seen_e: set[str] = set()
    ord_exp = [k for k in common_exp if not (k in seen_e or seen_e.add(k))]
    seen_a: set[str] = set()
    ord_act = [k for k in common_act if not (k in seen_a or seen_a.add(k))]
    if ord_exp != ord_act:
        issues.append({"type": "out_of_order_checkpoints", "expected_order": ord_exp, "actual_order": ord_act})

    # Field-by-field comparison on every matched checkpoint key
    compare_fields = ("batch_id", "collected_at", "status", "severity", "priority", "reason_code")
    for k in ord_exp:
        ecp = exp_map[k]
        acp = act_map[k]
        for fld in compare_fields:
            if fld in ecp and fld in acp and ecp[fld] != acp[fld]:
                issues.append({
                    "type": f"{fld}_mismatch",
                    "key": k,
                    "expected": ecp[fld],
                    "actual": acp[fld],
                })

    # Operational layer parity (incident creation, notification creation, delivery confirmation)
    if expected_operational is not None and actual_operational is not None:
        for fld in ("incident_created", "incident_priority", "notification_created", "delivery_confirmed", "delivery_state"):
            if fld in expected_operational and fld in actual_operational:
                if expected_operational[fld] != actual_operational[fld]:
                    issues.append({
                        "type": f"operational_{fld}_mismatch",
                        "expected": expected_operational[fld],
                        "actual": actual_operational[fld],
                    })

    return {
        "parity_ok": len(issues) == 0,
        "divergence_count": len(issues),
        "issues": issues,
    }
