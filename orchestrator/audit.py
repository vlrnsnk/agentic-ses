"""Tamper-evident audit log with hash chain."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class AuditLog:
    """JSONL audit log with hash chain for tamper evidence."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _compute_hash(self, record: dict[str, Any]) -> str:
        """Compute SHA256 of record JSON (sorted keys) without the hash field."""
        record_for_hash = {k: v for k, v in record.items() if k != "hash"}
        dumped = json.dumps(record_for_hash, sort_keys=True).encode("utf-8")
        return hashlib.sha256(dumped).hexdigest()

    def _get_prev_hash(self) -> str:
        """Get the hash of the last record, or 'GENESIS' if empty."""
        if not self.path.exists():
            return "GENESIS"

        lines = self.path.read_text().strip().split("\n")
        if not lines or not lines[0]:
            return "GENESIS"

        last_record = json.loads(lines[-1])
        return last_record.get("hash", "GENESIS")

    def append(
        self,
        *,
        run_id: str,
        node: str,
        decision: str,
        agent: str = "",
        model: str = "",
        input_hash: str = "",
        output_hash: str = "",
        tokens: int = 0,
        cost_usd: float = 0.0,
        detail: str = "",
    ) -> dict:
        """Append a record to the audit log."""
        prev_hash = self._get_prev_hash()

        record = {
            "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "run_id": run_id,
            "node": node,
            "agent": agent,
            "model": model,
            "input_hash": input_hash,
            "output_hash": output_hash,
            "tokens": tokens,
            "cost_usd": cost_usd,
            "decision": decision,
            "detail": detail,
            "prev_hash": prev_hash,
        }

        # Compute and add the hash
        record["hash"] = self._compute_hash(record)

        # Append as JSONL
        with self.path.open("a") as f:
            f.write(json.dumps(record, sort_keys=True) + "\n")

        return record

    def read_all(self) -> list[dict]:
        """Read all records in order."""
        if not self.path.exists():
            return []

        lines = self.path.read_text().strip().split("\n")
        if not lines or not lines[0]:
            return []

        return [json.loads(line) for line in lines]

    def verify(self) -> bool:
        """Verify the hash chain integrity."""
        records = self.read_all()
        if not records:
            return True

        prev_hash = "GENESIS"
        for record in records:
            # Check prev_hash matches
            if record.get("prev_hash") != prev_hash:
                return False

            # Check hash is correct
            expected_hash = self._compute_hash(record)
            if record.get("hash") != expected_hash:
                return False

            prev_hash = record["hash"]

        return True
