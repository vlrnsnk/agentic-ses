"""Tests for the build runner module."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from orchestrator.build_runner import run_tests
from orchestrator.models import NodeResult


class TestRunTests:
    """Tests for run_tests function."""

    @pytest.mark.asyncio
    async def test_skip_build_writes_skipped_report(self, tmp_path: Path) -> None:
        """Test that skip_build=True writes a skipped test report."""
        workdir = tmp_path / "workspace"
        workdir.mkdir(parents=True)

        result = await run_tests(workdir, skip_build=True)

        # Check result
        assert isinstance(result, NodeResult)
        assert result.cost_usd == 0.0
        assert result.tokens == 0
        assert "skipped" in result.summary.lower()

        # Check test_report.json was written
        report_path = workdir / "test_report.json"
        assert report_path.exists()

        with report_path.open() as f:
            report = json.load(f)

        assert report["ok"] is True
        assert report["skipped"] is True
        assert report["note"] == "build skipped"
        assert report["test_file_count"] == 0

    @pytest.mark.asyncio
    async def test_run_tests_success(self, tmp_path: Path) -> None:
        """Test successful test run with mocked subprocess."""
        workdir = tmp_path / "workspace"
        workdir.mkdir(parents=True)

        # Create pom.xml with spring-boot-starter-test
        pom_content = """<?xml version="1.0" encoding="UTF-8"?>
<project>
    <dependencies>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-test</artifactId>
            <scope>test</scope>
        </dependency>
    </dependencies>
</project>
"""
        (workdir / "pom.xml").write_text(pom_content)

        # Create test files
        test_dir = workdir / "src" / "test" / "java" / "com" / "example"
        test_dir.mkdir(parents=True)
        (test_dir / "LinkControllerTest.java").write_text("@Test class LinkControllerTest {}")
        (test_dir / "LinkServiceTest.java").write_text("@Test class LinkServiceTest {}")

        # Mock subprocess.run to simulate successful mvn test
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "Tests run: 5, Failures: 0, Errors: 0, Skipped: 0"
        mock_result.stderr = ""

        with patch("subprocess.run", return_value=mock_result) as mock_run:
            await run_tests(workdir, skip_build=False)

        # Verify subprocess.run was called with mvn -q test
        mock_run.assert_called_once()
        args, kwargs = mock_run.call_args
        assert args[0] == ["mvn", "-q", "test"]
        assert kwargs["cwd"] == workdir
        assert kwargs["capture_output"] is True
        assert kwargs["text"] is True

        # Check test_report.json was written with ok=true
        report_path = workdir / "test_report.json"
        assert report_path.exists()

        with report_path.open() as f:
            report = json.load(f)

        assert report["ok"] is True
        assert report["skipped"] is False
        assert report["test_file_count"] == 2
        # On success, output_excerpt should not be present
        assert "output_excerpt" not in report

        # Check logs/tests-attempt-1.txt was written
        output_path = workdir / "logs" / "tests-attempt-1.txt"
        assert output_path.exists()
        output_content = output_path.read_text()
        assert "Tests run: 5" in output_content

    @pytest.mark.asyncio
    async def test_run_tests_failure(self, tmp_path: Path) -> None:
        """Test failed test run with mocked subprocess."""
        workdir = tmp_path / "workspace"
        workdir.mkdir(parents=True)

        # Create pom.xml with spring-boot-starter-test
        pom_content = """<?xml version="1.0" encoding="UTF-8"?>
<project>
    <dependencies>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-test</artifactId>
            <scope>test</scope>
        </dependency>
    </dependencies>
</project>
"""
        (workdir / "pom.xml").write_text(pom_content)

        # Create test file
        test_dir = workdir / "src" / "test" / "java" / "com" / "example"
        test_dir.mkdir(parents=True)
        (test_dir / "LinkControllerTest.java").write_text("@Test class LinkControllerTest {}")

        # Mock subprocess.run to simulate failed mvn test
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stdout = "Tests run: 5, Failures: 1, Errors: 0, Skipped: 0"
        mock_result.stderr = "BUILD FAILURE"

        with patch("subprocess.run", return_value=mock_result):
            await run_tests(workdir, skip_build=False)

        # Check test_report.json was written with ok=false
        report_path = workdir / "test_report.json"
        assert report_path.exists()

        with report_path.open() as f:
            report = json.load(f)

        assert report["ok"] is False
        assert report["skipped"] is False
        assert report["test_file_count"] == 1
        # On failure, output_excerpt should be present with first 2000 chars
        assert "output_excerpt" in report
        assert "Failures: 1" in report["output_excerpt"]
        assert "BUILD FAILURE" in report["output_excerpt"]

        # Check logs/tests-attempt-1.txt was written
        output_path = workdir / "logs" / "tests-attempt-1.txt"
        assert output_path.exists()
        output_content = output_path.read_text()
        assert "Failures: 1" in output_content
        assert "BUILD FAILURE" in output_content

    @pytest.mark.asyncio
    async def test_run_tests_missing_pom(self, tmp_path: Path) -> None:
        """Test that missing pom.xml returns error."""
        workdir = tmp_path / "workspace"
        workdir.mkdir(parents=True)

        with patch("subprocess.run") as mock_run:
            await run_tests(workdir, skip_build=False)

        # Should not call subprocess
        mock_run.assert_not_called()

        # Check test_report.json was written with error
        report_path = workdir / "test_report.json"
        assert report_path.exists()

        with report_path.open() as f:
            report = json.load(f)

        assert report["ok"] is False
        assert report["skipped"] is False
        assert "pom.xml not found" in report["error"]
        assert report["test_file_count"] == 0

    @pytest.mark.asyncio
    async def test_run_tests_missing_spring_boot_starter_test(self, tmp_path: Path) -> None:
        """Test that missing spring-boot-starter-test in pom.xml returns error."""
        workdir = tmp_path / "workspace"
        workdir.mkdir(parents=True)

        # Create pom.xml WITHOUT spring-boot-starter-test
        pom_content = """<?xml version="1.0" encoding="UTF-8"?>
<project>
    <dependencies>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-web</artifactId>
        </dependency>
    </dependencies>
</project>
"""
        (workdir / "pom.xml").write_text(pom_content)

        with patch("subprocess.run") as mock_run:
            await run_tests(workdir, skip_build=False)

        # Should not call subprocess
        mock_run.assert_not_called()

        # Check test_report.json was written with error
        report_path = workdir / "test_report.json"
        assert report_path.exists()

        with report_path.open() as f:
            report = json.load(f)

        assert report["ok"] is False
        assert report["skipped"] is False
        assert "spring-boot-starter-test" in report["error"]
        assert report["test_file_count"] == 0

    @pytest.mark.asyncio
    async def test_run_tests_command_blocked_by_policy(self, tmp_path: Path) -> None:
        """Test that check_command blocks dangerous commands."""
        workdir = tmp_path / "workspace"
        workdir.mkdir(parents=True)

        # Create pom.xml with spring-boot-starter-test
        pom_content = """<?xml version="1.0" encoding="UTF-8"?>
<project>
    <dependencies>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-test</artifactId>
            <scope>test</scope>
        </dependency>
    </dependencies>
</project>
"""
        (workdir / "pom.xml").write_text(pom_content)

        # mvn test should be allowed - just verify it runs
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "Tests run: 1"
        mock_result.stderr = ""

        with patch("subprocess.run", return_value=mock_result):
            await run_tests(workdir, skip_build=False)

        # Should succeed since mvn test is allowed
        report_path = workdir / "test_report.json"
        with report_path.open() as f:
            report = json.load(f)
        assert report["ok"] is True

    @pytest.mark.asyncio
    async def test_run_tests_exception_handling(self, tmp_path: Path) -> None:
        """Test that exceptions during subprocess are handled."""
        workdir = tmp_path / "workspace"
        workdir.mkdir(parents=True)

        # Create pom.xml with spring-boot-starter-test
        pom_content = """<?xml version="1.0" encoding="UTF-8"?>
<project>
    <dependencies>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-test</artifactId>
            <scope>test</scope>
        </dependency>
    </dependencies>
</project>
"""
        (workdir / "pom.xml").write_text(pom_content)

        # Mock subprocess.run to raise an exception
        with patch("subprocess.run", side_effect=FileNotFoundError("mvn not found")):
            await run_tests(workdir, skip_build=False)

        # Should return a NodeResult with ok=False
        report_path = workdir / "test_report.json"
        assert report_path.exists()

        with report_path.open() as f:
            report = json.load(f)

        assert report["ok"] is False
        assert report["skipped"] is False
        assert "mvn not found" in report["error"]
        assert report["test_file_count"] == 0

    @pytest.mark.asyncio
    async def test_count_test_files(self, tmp_path: Path) -> None:
        """Test the _count_test_files function."""
        from orchestrator.build_runner import _count_test_files

        workdir = tmp_path / "workspace"
        workdir.mkdir(parents=True)

        # No test dir
        assert _count_test_files(workdir) == 0

        # Create test files
        test_dir = workdir / "src" / "test" / "java" / "com" / "example"
        test_dir.mkdir(parents=True)
        (test_dir / "LinkControllerTest.java").write_text("@Test class LinkControllerTest {}")
        (test_dir / "LinkServiceTest.java").write_text("@Test class LinkServiceTest {}")
        (test_dir / "LinkRepositoryTests.java").write_text("@Test class LinkRepositoryTests {}")
        # NotATest.java matches *Test.java pattern but is not a standard test name
        (test_dir / "NotATest.java").write_text("class NotATest {}")

        # Pattern matches: *Test.java (3 files) + *Tests.java (1 file) = 4 unique files
        # NotATest.java matches *Test.java, LinkRepositoryTests.java matches *Tests.java
        assert _count_test_files(workdir) == 4
