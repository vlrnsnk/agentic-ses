"""Metrics computation from audit log."""

import json
from datetime import datetime
from pathlib import Path


def compute_metrics(audit_path: Path) -> dict:
    """Compute reliability metrics from an audit log.

    Args:
        audit_path: Path to the audit.jsonl file.

    Returns:
        Dictionary with metrics:
        - success_rate: nodes with "passed" / distinct nodes started
        - retries: count of "retry" decisions
        - rollbacks: count of "rollback" decisions
        - safe_stops: count of "safe_stop" decisions
        - mttr_seconds: avg time from first gate_failed/retry/rollback to next passed
        - e2e_seconds: last timestamp - first timestamp
        - total_cost_usd: sum of cost_usd from "passed", "retry", and "safe_stop" records
        - total_tokens: sum of tokens from "passed", "retry", and "safe_stop" records
    """
    if not audit_path.exists():
        return {
            "success_rate": 0.0,
            "retries": 0,
            "rollbacks": 0,
            "safe_stops": 0,
            "mttr_seconds": 0.0,
            "e2e_seconds": 0.0,
            "total_cost_usd": 0.0,
            "total_tokens": 0,
        }

    records = []
    with audit_path.open() as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))

    if not records:
        return {
            "success_rate": 0.0,
            "retries": 0,
            "rollbacks": 0,
            "safe_stops": 0,
            "mttr_seconds": 0.0,
            "e2e_seconds": 0.0,
            "total_cost_usd": 0.0,
            "total_tokens": 0,
        }

    # Parse timestamps and track by node
    node_started: dict[str, datetime] = {}
    node_passed: dict[str, datetime] = {}
    node_failure_times: dict[str, list[datetime]] = {}  # gate_failed, retry, rollback

    retries = 0
    rollbacks = 0
    safe_stops = 0

    total_cost_usd = 0.0
    total_tokens = 0

    first_ts = None
    last_ts = None

    for record in records:
        ts_str = record.get("ts", "")
        try:
            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        except ValueError:
            continue

        if first_ts is None or ts < first_ts:
            first_ts = ts
        if last_ts is None or ts > last_ts:
            last_ts = ts

        node = record.get("node", "")
        decision = record.get("decision", "")
        cost_usd = record.get("cost_usd", 0.0)
        tokens = record.get("tokens", 0)

        if decision == "started":
            if node not in node_started:
                node_started[node] = ts
        elif decision == "passed":
            node_passed[node] = ts
            # Count cost/tokens from successful attempt
            total_cost_usd += cost_usd
            total_tokens += tokens
        elif decision == "retry":
            retries += 1
            # Count cost/tokens from failed attempt that will be retried
            total_cost_usd += cost_usd
            total_tokens += tokens
            if node not in node_failure_times:
                node_failure_times[node] = []
            node_failure_times[node].append(ts)
        elif decision == "rollback":
            rollbacks += 1
            # Rollback records carry 0 tokens/cost (usage already counted on retry/safe_stop)
            if node not in node_failure_times:
                node_failure_times[node] = []
            node_failure_times[node].append(ts)
        elif decision == "gate_failed":
            # Gate failed records carry 0 tokens/cost
            if node not in node_failure_times:
                node_failure_times[node] = []
            node_failure_times[node].append(ts)
        elif decision == "safe_stop":
            safe_stops += 1
            # Count cost/tokens from final failed attempt
            total_cost_usd += cost_usd
            total_tokens += tokens

    # Success rate: nodes with "passed" / distinct nodes started
    started_nodes = set(node_started.keys())
    passed_nodes = set(node_passed.keys())
    success_rate = len(passed_nodes) / len(started_nodes) if started_nodes else 0.0

    # MTTR: average time from first failure (gate_failed/retry/rollback) to next passed
    mttr_sum = 0.0
    mttr_count = 0

    for node in passed_nodes:
        passed_time = node_passed[node]
        failures = node_failure_times.get(node, [])
        if failures:
            first_failure = min(failures)
            mttr_seconds = (passed_time - first_failure).total_seconds()
            mttr_sum += mttr_seconds
            mttr_count += 1

    mttr_seconds = mttr_sum / mttr_count if mttr_count > 0 else 0.0

    # E2E seconds
    e2e_seconds = (last_ts - first_ts).total_seconds() if first_ts and last_ts else 0.0

    return {
        "success_rate": success_rate,
        "retries": retries,
        "rollbacks": rollbacks,
        "safe_stops": safe_stops,
        "mttr_seconds": mttr_seconds,
        "e2e_seconds": e2e_seconds,
        "total_cost_usd": total_cost_usd,
        "total_tokens": total_tokens,
    }


def render_table(metrics: dict) -> str:
    """Render metrics as a markdown table.

    Args:
        metrics: Dictionary from compute_metrics.

    Returns:
        Markdown table string.
    """
    lines = [
        "| Metric | Value |",
        "|---|---|",
        f"| Success Rate | {metrics['success_rate'] * 100:.1f}% |",
        f"| Retries | {metrics['retries']} |",
        f"| Rollbacks | {metrics['rollbacks']} |",
        f"| Safe Stops | {metrics['safe_stops']} |",
        f"| MTTR (s) | {metrics['mttr_seconds']:.1f} |",
        f"| E2E (s) | {metrics['e2e_seconds']:.1f} |",
        f"| Total Cost (USD) | ${metrics['total_cost_usd']:.4f} |",
        f"| Total Tokens | {metrics['total_tokens']} |",
    ]
    return "\n".join(lines)
