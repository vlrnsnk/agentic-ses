"""Tests for human-approval demonstration.

Tests three approval cases:
(a) No approval file exists: release is rejected, run ends,
    audit has approval_requested and rejected
(b) approvals/release.json {"approved": true}: release approved and DONE,
    audit has approval_requested and approved
(c) approvals/release.json {"approved": false}: rejected, no retry

Asserts audit order and hash chain integrity in each case.
"""

from pathlib import Path

import pytest

from orchestrator.approvals import FileApproval
from orchestrator.audit import AuditLog
from orchestrator.engine import Engine
from orchestrator.models import NodeResult, NodeSpec, Status


class TestDemoApproval:
    """Tests for the human-approval demonstration with release node."""

    @pytest.fixture
    def workdir(self, tmp_path: Path) -> Path:
        """Create a temporary work directory."""
        return tmp_path

    def _make_release_specs(self) -> list[NodeSpec]:
        """Create specs with a release node that requires approval."""
        return [
            NodeSpec(id="requirements", depends_on=[], entry_gates=[], exit_gates=[]),
            NodeSpec(id="design", depends_on=["requirements"], entry_gates=[], exit_gates=[]),
            NodeSpec(id="implement", depends_on=["design"], entry_gates=[], exit_gates=[]),
            NodeSpec(id="tests", depends_on=["implement"], entry_gates=[], exit_gates=[]),
            NodeSpec(
                id="release",
                depends_on=["tests"],
                entry_gates=[],
                exit_gates=[],
                requires_approval=True,
            ),
        ]

    def _make_handlers(self, call_counts: dict[str, int]) -> dict[str, callable]:
        """Create dummy handlers that write small files and track call counts."""

        def make_handler(node_id: str, content: str):
            async def handler(ctx):
                call_counts[node_id] = call_counts.get(node_id, 0) + 1
                artifact = ctx.workspace.write(f"{node_id}_output.txt", content)
                return NodeResult(
                    artifacts=[artifact],
                    tokens=10,
                    cost_usd=0.001,
                    summary=f"Executed {node_id}",
                )

            return handler

        handlers = {}
        node_contents = {
            "requirements": "requirements content",
            "design": "design content",
            "implement": "implement content",
            "tests": "tests content",
            "release": "release content",
        }
        for node_id, content in node_contents.items():
            handlers[node_id] = make_handler(node_id, content)
        return handlers

    # ============================================================
    # CASE A: No approval file exists
    # ============================================================

    @pytest.mark.asyncio
    async def test_case_a_no_approval_file(self, workdir: Path):
        """Case A: No approval file → release rejected, audit has
        approval_requested and rejected."""
        # Set up empty approvals directory (no release.json)
        approvals_dir = workdir / "approvals"
        approvals_dir.mkdir(parents=True)

        specs = self._make_release_specs()
        call_counts: dict[str, int] = {}
        handlers = self._make_handlers(call_counts)

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="approval-case-a",
            approvals=FileApproval(approvals_dir),
        )

        final_state = await engine.run()

        # All upstream nodes should be DONE
        for node_id in ["requirements", "design", "implement", "tests"]:
            assert final_state.nodes[node_id].status == Status.DONE

        # Release should be FAILED (rejected)
        assert final_state.nodes["release"].status == Status.FAILED

        # All upstream handlers called once, release handler called once
        for node_id in ["requirements", "design", "implement", "tests"]:
            assert call_counts[node_id] == 1, f"{node_id} should be called once"
        assert call_counts["release"] == 1, "release should be called once"

        # Audit log should have approval_requested then rejected for release
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()

        release_decisions = [
            r["decision"]
            for r in records
            if r["node"] == "release"
            and r["decision"] in ("started", "approval_requested", "approved", "rejected", "passed")
        ]

        # Expected: started → approval_requested → rejected
        assert release_decisions == ["started", "approval_requested", "rejected"], (
            f"Expected ['started', 'approval_requested', 'rejected'], got {release_decisions}"
        )

        # Audit chain should verify
        assert audit.verify() is True, "Audit chain should verify"

    # ============================================================
    # CASE B: approvals/release.json {"approved": true}
    # ============================================================

    @pytest.mark.asyncio
    async def test_case_b_approved_true(self, workdir: Path):
        """Case B: approvals/release.json {"approved": true} → release
        approved and DONE."""
        # Set up approvals directory with approved=true
        approvals_dir = workdir / "approvals"
        approvals_dir.mkdir(parents=True)
        (approvals_dir / "release.json").write_text('{"approved": true}\n')

        specs = self._make_release_specs()
        call_counts: dict[str, int] = {}
        handlers = self._make_handlers(call_counts)

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="approval-case-b",
            approvals=FileApproval(approvals_dir),
        )

        final_state = await engine.run()

        # All nodes should be DONE
        for node_id in ["requirements", "design", "implement", "tests", "release"]:
            assert final_state.nodes[node_id].status == Status.DONE

        # All handlers called once
        for node_id in ["requirements", "design", "implement", "tests", "release"]:
            assert call_counts[node_id] == 1, f"{node_id} should be called once"

        # Audit log should have approval_requested then approved for release
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()

        release_decisions = [
            r["decision"]
            for r in records
            if r["node"] == "release"
            and r["decision"] in ("started", "approval_requested", "approved", "rejected", "passed")
        ]

        # Expected: started → approval_requested → approved → passed
        assert release_decisions == ["started", "approval_requested", "approved", "passed"], (
            f"Expected ['started', 'approval_requested', 'approved', 'passed'], "
            f"got {release_decisions}"
        )

        # Audit chain should verify
        assert audit.verify() is True, "Audit chain should verify"

    # ============================================================
    # CASE C: approvals/release.json {"approved": false}
    # ============================================================

    @pytest.mark.asyncio
    async def test_case_c_approved_false(self, workdir: Path):
        """Case C: approvals/release.json {"approved": false} → rejected,
        no retry."""
        # Set up approvals directory with approved=false
        approvals_dir = workdir / "approvals"
        approvals_dir.mkdir(parents=True)
        (approvals_dir / "release.json").write_text('{"approved": false}\n')

        specs = self._make_release_specs()
        call_counts: dict[str, int] = {}
        handlers = self._make_handlers(call_counts)

        engine = Engine(
            specs=specs,
            handlers=handlers,
            workdir=workdir,
            run_id="approval-case-c",
            approvals=FileApproval(approvals_dir),
        )

        final_state = await engine.run()

        # Upstream nodes DONE, release FAILED
        for node_id in ["requirements", "design", "implement", "tests"]:
            assert final_state.nodes[node_id].status == Status.DONE
        assert final_state.nodes["release"].status == Status.FAILED

        # All handlers called once (no retry on rejection)
        for node_id in ["requirements", "design", "implement", "tests", "release"]:
            assert call_counts[node_id] == 1, f"{node_id} should be called once"

        # Audit log should have approval_requested then rejected for release
        audit = AuditLog(workdir / "audit.jsonl")
        records = audit.read_all()

        release_decisions = [
            r["decision"]
            for r in records
            if r["node"] == "release"
            and r["decision"] in ("started", "approval_requested", "approved", "rejected", "passed")
        ]

        # Expected: started → approval_requested → rejected
        assert release_decisions == ["started", "approval_requested", "rejected"], (
            f"Expected ['started', 'approval_requested', 'rejected'], got {release_decisions}"
        )

        # Verify NO retry records for release
        retry_records = [r for r in records if r["decision"] == "retry" and r["node"] == "release"]
        assert len(retry_records) == 0, "Should NOT have retry records for rejected approval"

        # Audit chain should verify
        assert audit.verify() is True, "Audit chain should verify"

    # ============================================================
    # ADDITIONAL: Verify hash chain integrity across all cases
    # ============================================================

    @pytest.mark.asyncio
    async def test_all_cases_audit_chain_integrity(self, workdir: Path):
        """Verify audit chain integrity for all three cases in sequence."""
        # We'll run all three cases in the same temp dir but with different subdirs
        for case_name, approval_content in [
            ("case_a", None),  # No file
            ("case_b", '{"approved": true}'),
            ("case_c", '{"approved": false}'),
        ]:
            case_dir = workdir / case_name
            case_dir.mkdir(parents=True)

            approvals_dir = case_dir / "approvals"
            approvals_dir.mkdir(parents=True)
            if approval_content:
                (approvals_dir / "release.json").write_text(approval_content + "\n")

            specs = self._make_release_specs()
            call_counts: dict[str, int] = {}
            handlers = self._make_handlers(call_counts)

            engine = Engine(
                specs=specs,
                handlers=handlers,
                workdir=case_dir,
                run_id=f"approval-{case_name}",
                approvals=FileApproval(approvals_dir),
            )

            await engine.run()

            # Verify audit chain for this case
            audit = AuditLog(case_dir / "audit.jsonl")
            assert audit.verify() is True, f"Audit chain should verify for {case_name}"

    # ============================================================
    # FILEAPPROVAL UNIT TESTS
    # ============================================================

    def test_file_approval_no_file_returns_false(self, workdir: Path):
        """FileApproval.request returns False when approval file doesn't exist."""
        approvals_dir = workdir / "approvals"
        approvals_dir.mkdir(parents=True)

        provider = FileApproval(approvals_dir)
        result = provider.request("release", "Release summary")
        assert result is False

    def test_file_approval_approved_true_returns_true(self, workdir: Path):
        """FileApproval.request returns True when file has approved: true."""
        approvals_dir = workdir / "approvals"
        approvals_dir.mkdir(parents=True)
        (approvals_dir / "release.json").write_text('{"approved": true}\n')

        provider = FileApproval(approvals_dir)
        result = provider.request("release", "Release summary")
        assert result is True

    def test_file_approval_approved_false_returns_false(self, workdir: Path):
        """FileApproval.request returns False when file has approved: false."""
        approvals_dir = workdir / "approvals"
        approvals_dir.mkdir(parents=True)
        (approvals_dir / "release.json").write_text('{"approved": false}\n')

        provider = FileApproval(approvals_dir)
        result = provider.request("release", "Release summary")
        assert result is False

    def test_file_approval_missing_approved_key_returns_false(self, workdir: Path):
        """FileApproval.request returns False when approved key is missing."""
        approvals_dir = workdir / "approvals"
        approvals_dir.mkdir(parents=True)
        (approvals_dir / "release.json").write_text('{"other": "value"}\n')

        provider = FileApproval(approvals_dir)
        result = provider.request("release", "Release summary")
        assert result is False

    def test_file_approval_invalid_json_returns_false(self, workdir: Path):
        """FileApproval.request returns False on invalid JSON."""
        approvals_dir = workdir / "approvals"
        approvals_dir.mkdir(parents=True)
        (approvals_dir / "release.json").write_text("not valid json\n")

        provider = FileApproval(approvals_dir)
        result = provider.request("release", "Release summary")
        assert result is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
