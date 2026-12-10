"""Tests for gates."""

import json
from pathlib import Path

from orchestrator.context import RunContext
from orchestrator.gates import GATES, run_gates
from orchestrator.models import NodeSpec
from orchestrator.state import RunState


def make_context(tmp_path: Path, run_id: str = "test-run") -> RunContext:
    """Create a RunContext for testing."""
    state = RunState(run_id=run_id)
    spec = NodeSpec(id="test-node")
    from orchestrator.audit import AuditLog
    from orchestrator.workspace import Workspace

    audit = AuditLog(tmp_path / "audit.jsonl")
    workspace = Workspace(tmp_path)
    workspace.init()
    return RunContext(
        run_id=run_id,
        workdir=tmp_path,
        state=state,
        spec=spec,
        audit=audit,
        workspace=workspace,
    )


def test_artifact_exists_pass(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "output.txt").write_text("hello")
    result = GATES["artifact_exists"](ctx, "output.txt")
    assert result.ok is True
    assert "exists" in result.reason


def test_artifact_exists_fail(tmp_path: Path):
    ctx = make_context(tmp_path)
    result = GATES["artifact_exists"](ctx, "missing.txt")
    assert result.ok is False
    assert "not found" in result.reason


def test_json_valid_pass(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "data.json").write_text('{"key": "value"}')
    result = GATES["json_valid"](ctx, "data.json")
    assert result.ok is True
    assert "Valid JSON" in result.reason


def test_json_valid_fail_invalid_json(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "bad.json").write_text("{not valid}")
    result = GATES["json_valid"](ctx, "bad.json")
    assert result.ok is False
    assert "Invalid JSON" in result.reason


def test_json_valid_fail_missing(tmp_path: Path):
    ctx = make_context(tmp_path)
    result = GATES["json_valid"](ctx, "missing.json")
    assert result.ok is False
    assert "not found" in result.reason


def test_no_open_questions_pass_empty(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "requirements.json").write_text(json.dumps({"problem": "x", "open_questions": []}))
    result = GATES["no_open_questions"](ctx, "requirements.json")
    assert result.ok is True
    assert "No open questions" in result.reason
    assert result.pause is False


def test_no_open_questions_pass_missing_key(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "requirements.json").write_text(json.dumps({"problem": "x"}))
    result = GATES["no_open_questions"](ctx, "requirements.json")
    assert result.ok is True


def test_no_open_questions_fail_with_questions(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "requirements.json").write_text(
        json.dumps({"problem": "x", "open_questions": ["q1", "q2"]})
    )
    result = GATES["no_open_questions"](ctx, "requirements.json")
    assert result.ok is False
    assert result.pause is True
    assert "q1" in result.reason
    assert "q2" in result.reason


def test_no_open_questions_fail_missing_file(tmp_path: Path):
    ctx = make_context(tmp_path)
    result = GATES["no_open_questions"](ctx, "missing.json")
    assert result.ok is False
    assert "not found" in result.reason


def test_tests_passed_pass(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "test_report.json").write_text(json.dumps({"ok": True}))
    result = GATES["tests_passed"](ctx, "test_report.json")
    assert result.ok is True
    assert "passed" in result.reason.lower()


def test_tests_passed_fail_false(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "test_report.json").write_text(json.dumps({"ok": False}))
    result = GATES["tests_passed"](ctx, "test_report.json")
    assert result.ok is False
    assert "failed" in result.reason.lower()


def test_tests_passed_fail_missing_ok(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "test_report.json").write_text(json.dumps({"skipped": True}))
    result = GATES["tests_passed"](ctx, "test_report.json")
    assert result.ok is False


def test_tests_passed_fail_missing_file(tmp_path: Path):
    ctx = make_context(tmp_path)
    result = GATES["tests_passed"](ctx, "missing.json")
    assert result.ok is False
    assert result.reason == "test_report.json missing"


def test_tests_passed_fail_includes_excerpt(tmp_path: Path):
    """Test that tests_passed gate includes output_excerpt (first 500 chars) in reason."""
    ctx = make_context(tmp_path)
    long_output = "x" * 1000  # 1000 chars
    report = {"ok": False, "output_excerpt": long_output}
    (tmp_path / "test_report.json").write_text(json.dumps(report))
    result = GATES["tests_passed"](ctx, "test_report.json")
    assert result.ok is False
    # Should include first 500 chars of excerpt
    assert "x" * 500 in result.reason
    assert len(result.reason) >= 500


def test_tests_passed_fail_excerpt_truncated_to_500(tmp_path: Path):
    """Test that tests_passed gate truncates excerpt to 500 chars."""
    ctx = make_context(tmp_path)
    long_output = "A" * 600 + "B" * 400  # 1000 chars, first 500 are 'A's
    report = {"ok": False, "output_excerpt": long_output}
    (tmp_path / "test_report.json").write_text(json.dumps(report))
    result = GATES["tests_passed"](ctx, "test_report.json")
    assert result.ok is False
    # Should only include first 500 chars
    assert "A" * 500 in result.reason
    assert "B" not in result.reason  # B starts at position 600, should not be in first 500


def test_no_high_findings_pass_empty(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text(json.dumps([]))
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is True
    assert "No high" in result.reason


def test_no_high_findings_pass_only_low(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text(json.dumps([{"severity": "low", "rule": "rule1"}]))
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is True


def test_no_high_findings_pass_medium(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text(json.dumps([{"severity": "medium", "rule": "rule1"}]))
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is True


def test_no_high_findings_fail_high(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text(json.dumps([{"severity": "high", "rule": "rule1"}]))
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is False
    assert "high" in result.reason.lower()


def test_no_high_findings_fail_critical(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text(json.dumps([{"severity": "critical", "rule": "rule1"}]))
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is False
    assert "critical" in result.reason.lower()


def test_no_high_findings_fail_multiple(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text(
        json.dumps(
            [
                {"severity": "high", "rule": "rule1"},
                {"severity": "critical", "rule": "rule2"},
            ]
        )
    )
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is False
    assert "rule1" in result.reason
    assert "rule2" in result.reason


def test_no_high_findings_fail_not_list(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text(json.dumps({"not": "a list"}))
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is False
    assert "not a list" in result.reason


def test_no_high_findings_pass_object_form(tmp_path: Path):
    ctx = make_context(tmp_path)
    findings_data = {
        "findings": [
            {"severity": "low", "rule": "rule1"},
            {"severity": "medium", "rule": "rule2"},
        ]
    }
    (tmp_path / "findings.json").write_text(json.dumps(findings_data))
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is True
    assert "No high" in result.reason


def test_no_high_findings_fail_object_form_high(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text(
        json.dumps({"findings": [{"severity": "high", "rule": "rule1"}]})
    )
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is False
    assert "high" in result.reason.lower()


def test_no_high_findings_fail_object_form_critical(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text(
        json.dumps({"findings": [{"severity": "critical", "rule": "rule1"}]})
    )
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is False
    assert "critical" in result.reason.lower()


def test_no_high_findings_fail_object_form_findings_not_list(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text(json.dumps({"findings": "not a list"}))
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is False
    assert "not a list" in result.reason


def test_no_high_findings_fail_invalid_json(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "findings.json").write_text("{not valid json")
    result = GATES["no_high_findings"](ctx, "findings.json")
    assert result.ok is False
    assert "Invalid JSON" in result.reason


def test_no_high_findings_fail_missing_file(tmp_path: Path):
    ctx = make_context(tmp_path)
    result = GATES["no_high_findings"](ctx, "missing.json")
    assert result.ok is False
    assert "not found" in result.reason


def test_run_gates_unknown_gate(tmp_path: Path):
    ctx = make_context(tmp_path)
    results = run_gates(ctx, ["unknown_gate:arg"])
    assert len(results) == 1
    assert results[0].ok is False
    assert "Unknown gate" in results[0].reason


def test_run_gates_invalid_spec(tmp_path: Path):
    ctx = make_context(tmp_path)
    results = run_gates(ctx, ["no_colon"])
    assert len(results) == 1
    assert results[0].ok is False
    assert "missing" in results[0].reason.lower()


def test_run_gates_multiple(tmp_path: Path):
    ctx = make_context(tmp_path)
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "b.json").write_text('{"ok": true}')
    results = run_gates(ctx, ["artifact_exists:a.txt", "tests_passed:b.json"])
    assert len(results) == 2
    assert results[0].ok is True
    assert results[1].ok is True


def test_analysis_valid_pass(tmp_path: Path):
    """analysis_valid passes when impacted_files exist in workspace."""
    ctx = make_context(tmp_path)
    # Create analysis.json with impacted files
    (tmp_path / "analysis.json").write_text(
        json.dumps({"impacted_files": ["src/main/java/Existing.java"]})
    )
    # Create the impacted file in workspace
    (tmp_path / "src" / "main" / "java").mkdir(parents=True)
    (tmp_path / "src" / "main" / "java" / "Existing.java").write_text("public class Existing {}")

    result = GATES["analysis_valid"](ctx, "analysis.json")
    assert result.ok is True
    assert "impacted file" in result.reason.lower()


def test_analysis_valid_fail_no_impacted_files(tmp_path: Path):
    """analysis_valid fails when no impacted files listed."""
    ctx = make_context(tmp_path)
    (tmp_path / "analysis.json").write_text(json.dumps({"impacted_files": []}))

    result = GATES["analysis_valid"](ctx, "analysis.json")
    assert result.ok is False
    assert "at least 1 impacted file" in result.reason


def test_analysis_valid_fail_missing_impacted_file(tmp_path: Path):
    """analysis_valid fails when impacted file doesn't exist in workspace."""
    ctx = make_context(tmp_path)
    (tmp_path / "analysis.json").write_text(
        json.dumps({"impacted_files": ["src/main/java/Missing.java"]})
    )
    # Don't create the file

    result = GATES["analysis_valid"](ctx, "analysis.json")
    assert result.ok is False
    assert "Missing.java" in result.reason
    assert "missing" in result.reason.lower()


def test_analysis_valid_fail_multiple_missing(tmp_path: Path):
    """analysis_valid fails with all missing paths listed."""
    ctx = make_context(tmp_path)
    (tmp_path / "analysis.json").write_text(
        json.dumps({"impacted_files": ["src/main/java/A.java", "src/main/java/B.java"]})
    )
    # Only create A.java
    (tmp_path / "src" / "main" / "java").mkdir(parents=True)
    (tmp_path / "src" / "main" / "java" / "A.java").write_text("public class A {}")

    result = GATES["analysis_valid"](ctx, "analysis.json")
    assert result.ok is False
    assert "B.java" in result.reason
    assert "A.java" not in result.reason  # Only missing files listed


def test_analysis_valid_fail_missing_analysis_file(tmp_path: Path):
    """analysis_valid fails when analysis.json doesn't exist."""
    ctx = make_context(tmp_path)
    result = GATES["analysis_valid"](ctx, "analysis.json")
    assert result.ok is False
    assert "not found" in result.reason


def test_analysis_valid_fail_invalid_json(tmp_path: Path):
    """analysis_valid fails when analysis.json is invalid JSON."""
    ctx = make_context(tmp_path)
    (tmp_path / "analysis.json").write_text("{not valid}")
    result = GATES["analysis_valid"](ctx, "analysis.json")
    assert result.ok is False
    assert "Invalid JSON" in result.reason


def test_analysis_valid_pass_with_new_files(tmp_path: Path):
    """analysis_valid passes when new_files don't exist in workspace."""
    ctx = make_context(tmp_path)
    # Create analysis.json with impacted files and new_files
    (tmp_path / "analysis.json").write_text(
        json.dumps(
            {
                "impacted_files": ["src/main/java/Existing.java"],
                "new_files": ["src/main/java/NewClass.java", "src/test/java/NewTest.java"],
            }
        )
    )
    # Create the impacted file in workspace
    (tmp_path / "src" / "main" / "java").mkdir(parents=True)
    (tmp_path / "src" / "main" / "java" / "Existing.java").write_text("public class Existing {}")

    result = GATES["analysis_valid"](ctx, "analysis.json")
    assert result.ok is True
    assert "impacted file" in result.reason.lower()
    assert "new file" in result.reason.lower()


def test_analysis_valid_pass_missing_new_files_key(tmp_path: Path):
    """analysis_valid passes when new_files key is missing (counts as empty)."""
    ctx = make_context(tmp_path)
    # Create analysis.json without new_files key
    (tmp_path / "analysis.json").write_text(
        json.dumps({"impacted_files": ["src/main/java/Existing.java"]})
    )
    # Create the impacted file in workspace
    (tmp_path / "src" / "main" / "java").mkdir(parents=True)
    (tmp_path / "src" / "main" / "java" / "Existing.java").write_text("public class Existing {}")

    result = GATES["analysis_valid"](ctx, "analysis.json")
    assert result.ok is True
    assert "impacted file" in result.reason.lower()
    assert "0 new file" in result.reason.lower()


def test_analysis_valid_fail_new_files_clash(tmp_path: Path):
    """analysis_valid fails when new_files path already exists in workspace."""
    ctx = make_context(tmp_path)
    # Create analysis.json with new_files that already exist
    (tmp_path / "analysis.json").write_text(
        json.dumps(
            {
                "impacted_files": ["src/main/java/Existing.java"],
                "new_files": ["src/main/java/Existing.java", "src/main/java/AlsoExists.java"],
            }
        )
    )
    # Create the files in workspace (they already exist)
    (tmp_path / "src" / "main" / "java").mkdir(parents=True)
    (tmp_path / "src" / "main" / "java" / "Existing.java").write_text("public class Existing {}")
    (tmp_path / "src" / "main" / "java" / "AlsoExists.java").write_text(
        "public class AlsoExists {}"
    )

    result = GATES["analysis_valid"](ctx, "analysis.json")
    assert result.ok is False
    assert "clashes" in result.reason.lower()
    assert "Existing.java" in result.reason
    assert "AlsoExists.java" in result.reason


def test_analysis_valid_fail_multiple_new_files_clash(tmp_path: Path):
    """analysis_valid fails with all clashing new_files paths listed."""
    ctx = make_context(tmp_path)
    (tmp_path / "analysis.json").write_text(
        json.dumps(
            {
                "impacted_files": ["src/main/java/Existing.java"],
                "new_files": [
                    "src/main/java/A.java",
                    "src/main/java/B.java",
                    "src/main/java/C.java",
                ],
            }
        )
    )
    # Only create A.java and C.java (B.java doesn't exist)
    (tmp_path / "src" / "main" / "java").mkdir(parents=True)
    (tmp_path / "src" / "main" / "java" / "Existing.java").write_text("public class Existing {}")
    (tmp_path / "src" / "main" / "java" / "A.java").write_text("public class A {}")
    (tmp_path / "src" / "main" / "java" / "C.java").write_text("public class C {}")

    result = GATES["analysis_valid"](ctx, "analysis.json")
    assert result.ok is False
    assert "clashes" in result.reason.lower()
    assert "A.java" in result.reason
    assert "C.java" in result.reason
    assert "B.java" not in result.reason  # Only clashes listed
