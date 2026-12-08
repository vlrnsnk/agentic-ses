"""Tests for orchestrator/state.py."""

import json
from pathlib import Path

import pytest

from orchestrator.models import Artifact, Status
from orchestrator.state import NodeState, RunState


class TestNodeState:
    def test_defaults(self):
        ns = NodeState()
        assert ns.status == Status.PENDING
        assert ns.attempts == 0
        assert ns.inputs == {}

    def test_custom_values(self):
        ns = NodeState(status=Status.RUNNING, attempts=3, inputs={"a.txt": "sha123"})
        assert ns.status == Status.RUNNING
        assert ns.attempts == 3
        assert ns.inputs == {"a.txt": "sha123"}


class TestRunState:
    def test_defaults(self):
        rs = RunState(run_id="run-1")
        assert rs.run_id == "run-1"
        assert rs.nodes == {}
        assert rs.artifacts == {}
        assert rs.lineage == []
        assert rs.cost_usd == 0.0
        assert rs.safe_stop is None
        assert rs.paused is None

    def test_save_load_roundtrip(self, tmp_path: Path):
        state_path = tmp_path / "state.json"
        rs = RunState(run_id="run-1")
        rs.nodes["n1"] = NodeState(status=Status.DONE, attempts=1, inputs={"in.txt": "abc"})
        rs.artifacts["out.txt"] = Artifact(path="out.txt", sha256="def", produced_by="n1")
        rs.lineage.append({"node": "n1", "produced": ["out.txt"], "consumed": {"in.txt": "abc"}})
        rs.cost_usd = 1.5
        rs.safe_stop = "retries exhausted"
        rs.paused = "waiting for approval"

        rs.save(state_path)
        loaded = RunState.load(state_path)

        assert loaded.run_id == "run-1"
        assert loaded.nodes["n1"].status == Status.DONE
        assert loaded.nodes["n1"].attempts == 1
        assert loaded.nodes["n1"].inputs == {"in.txt": "abc"}
        assert loaded.artifacts["out.txt"].path == "out.txt"
        assert loaded.artifacts["out.txt"].sha256 == "def"
        assert loaded.artifacts["out.txt"].produced_by == "n1"
        expected_lineage = [{"node": "n1", "produced": ["out.txt"], "consumed": {"in.txt": "abc"}}]
        assert loaded.lineage == expected_lineage
        assert loaded.cost_usd == 1.5
        assert loaded.safe_stop == "retries exhausted"
        assert loaded.paused == "waiting for approval"

    def test_save_is_atomic_no_tmp_left(self, tmp_path: Path):
        state_path = tmp_path / "state.json"
        rs = RunState(run_id="run-1")
        rs.save(state_path)

        # Check no .tmp files left behind
        tmp_files = list(tmp_path.glob("*.tmp"))
        assert len(tmp_files) == 0

        # File exists and is valid JSON
        assert state_path.exists()
        data = json.loads(state_path.read_text())
        assert data["run_id"] == "run-1"

    def test_producers_of(self, tmp_path: Path):
        rs = RunState(run_id="run-1")
        rs.lineage = [
            {"node": "a", "produced": ["x.txt", "y.txt"], "consumed": {}},
            {"node": "b", "produced": ["z.txt"], "consumed": {"x.txt": "sha1"}},
            {"node": "c", "produced": [], "consumed": {"y.txt": "sha2", "z.txt": "sha3"}},
        ]
        assert rs.producers_of("x.txt") == ["a"]
        assert rs.producers_of("y.txt") == ["a"]
        assert rs.producers_of("z.txt") == ["b"]
        assert rs.producers_of("missing.txt") == []

    def test_consumers_of(self, tmp_path: Path):
        rs = RunState(run_id="run-1")
        rs.lineage = [
            {"node": "a", "produced": ["x.txt"], "consumed": {}},
            {"node": "b", "produced": ["y.txt"], "consumed": {"x.txt": "sha1"}},
            {"node": "c", "produced": ["z.txt"], "consumed": {"x.txt": "sha2", "y.txt": "sha3"}},
        ]
        assert rs.consumers_of("x.txt") == ["b", "c"]
        assert rs.consumers_of("y.txt") == ["c"]
        assert rs.consumers_of("z.txt") == []
        assert rs.consumers_of("missing.txt") == []

    def test_load_missing_file_raises(self, tmp_path: Path):
        missing = tmp_path / "missing.json"
        with pytest.raises(FileNotFoundError):
            RunState.load(missing)

    def test_load_invalid_json_raises(self, tmp_path: Path):
        bad = tmp_path / "bad.json"
        bad.write_text("not json")
        with pytest.raises(json.JSONDecodeError):
            RunState.load(bad)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
