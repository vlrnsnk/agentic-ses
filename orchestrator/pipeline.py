"""Pipeline builder for the orchestrator SDLC."""

from orchestrator.agents.analysis import AnalysisAgent
from orchestrator.agents.design import DesignAgent
from orchestrator.agents.generic import (
    DocsAgent,
    TestPlanAgent,
    TestsAgent,
)
from orchestrator.agents.implement import ImplementAgent
from orchestrator.agents.requirements import RequirementsAgent
from orchestrator.agents.security import SecurityAgent
from orchestrator.build_runner import run_tests
from orchestrator.context import Handler, RunContext
from orchestrator.llm.base import LLMClient
from orchestrator.models import NodeResult, NodeSpec


def _build_requirements_spec() -> NodeSpec:
    """Build the requirements node specification."""
    return NodeSpec(
        id="requirements",
        depends_on=[],
        entry_gates=[],
        exit_gates=[
            "json_valid:requirements.json",
            "no_open_questions:requirements.json",
        ],
    )


def _build_analysis_spec() -> NodeSpec:
    """Build the analysis node specification (brownfield only)."""
    return NodeSpec(
        id="analysis",
        depends_on=["requirements"],
        entry_gates=[],
        exit_gates=["json_valid:analysis.json", "analysis_valid:analysis.json"],
    )


def _build_design_spec(brownfield: bool) -> NodeSpec:
    """Build the design node specification."""
    depends_on = ["analysis"] if brownfield else ["requirements"]
    return NodeSpec(
        id="design",
        depends_on=depends_on,
        entry_gates=[],
        exit_gates=["artifact_exists:design/openapi.yaml"],
    )


def _build_implement_spec() -> NodeSpec:
    """Build the implement node specification."""
    return NodeSpec(
        id="implement",
        depends_on=["design"],
        entry_gates=[],
        exit_gates=[],
        mutates=True,
        max_retries=4,
    )


def _build_test_plan_spec() -> NodeSpec:
    """Build the test_plan node specification."""
    return NodeSpec(
        id="test_plan",
        depends_on=["design"],
        entry_gates=[],
        exit_gates=[],
    )


def _build_tests_spec() -> NodeSpec:
    """Build the tests node specification."""
    return NodeSpec(
        id="tests",
        depends_on=["implement", "test_plan"],
        entry_gates=[],
        exit_gates=["tests_passed:test_report.json"],
        mutates=True,
        max_retries=4,
    )


def _build_docs_spec() -> NodeSpec:
    """Build the docs node specification."""
    return NodeSpec(
        id="docs",
        depends_on=["design"],
        entry_gates=[],
        exit_gates=[],
    )


def _build_security_spec() -> NodeSpec:
    """Build the security node specification."""
    return NodeSpec(
        id="security",
        depends_on=["implement", "tests", "docs"],
        entry_gates=[],
        exit_gates=["no_high_findings:findings.json"],
    )


def _build_release_spec() -> NodeSpec:
    """Build the release node specification."""
    return NodeSpec(
        id="release",
        depends_on=["security"],
        entry_gates=[],
        exit_gates=[],
        requires_approval=True,
    )


def _make_tests_handler(llm: LLMClient | None, skip_build: bool = False) -> Handler:
    """Create a tests handler that writes test files then runs mvn test."""

    async def handler(ctx: RunContext) -> NodeResult:
        """Write test files using TestsAgent, then run mvn test."""
        # First, generate test files
        test_agent = TestsAgent(llm)
        test_result = await test_agent.run(ctx)

        # Get attempt number for log file naming (attempts is 0-indexed, so +1 for 1-indexed)
        node_state = ctx.state.nodes.get(ctx.spec.id)
        attempt = (node_state.attempts + 1) if node_state else 1

        # Then run the build/test
        build_result = await run_tests(
            ctx.workdir, skip_build=skip_build, node_id=ctx.spec.id, attempt=attempt
        )

        # Combine results
        combined_artifacts = test_result.artifacts + build_result.artifacts
        combined_tokens = test_result.tokens + build_result.tokens
        combined_cost = test_result.cost_usd + build_result.cost_usd
        test_file_count = len(test_result.artifacts)
        combined_summary = f"Tests: wrote {test_file_count} file(s); {build_result.summary}"

        return NodeResult(
            artifacts=combined_artifacts,
            tokens=combined_tokens,
            cost_usd=combined_cost,
            summary=combined_summary,
        )

    return handler


def _make_requirements_handler(llm: LLMClient | None) -> Handler:
    """Create a requirements handler with LLM baked in."""

    async def handler(ctx: RunContext) -> NodeResult:
        agent = RequirementsAgent(llm)
        return await agent.run(ctx)

    return handler


def _make_analysis_handler(llm: LLMClient | None) -> Handler:
    """Create an analysis handler with LLM baked in."""

    async def handler(ctx: RunContext) -> NodeResult:
        agent = AnalysisAgent(llm)
        return await agent.run(ctx)

    return handler


def _make_design_handler(llm: LLMClient | None) -> Handler:
    """Create a design handler with LLM baked in."""

    async def handler(ctx: RunContext) -> NodeResult:
        agent = DesignAgent(llm)
        return await agent.run(ctx)

    return handler


def _make_implement_handler(llm: LLMClient | None, skip_build: bool = False) -> Handler:
    """Create an implement handler with LLM baked in."""

    async def handler(ctx: RunContext) -> NodeResult:
        agent = ImplementAgent(llm, skip_build=skip_build)
        return await agent.run(ctx)

    return handler


def _make_test_plan_handler(llm: LLMClient | None) -> Handler:
    """Create a test_plan handler with LLM baked in."""

    async def handler(ctx: RunContext) -> NodeResult:
        agent = TestPlanAgent(llm)
        return await agent.run(ctx)

    return handler


def _make_docs_handler(llm: LLMClient | None) -> Handler:
    """Create a docs handler with LLM baked in."""

    async def handler(ctx: RunContext) -> NodeResult:
        agent = DocsAgent(llm)
        return await agent.run(ctx)

    return handler


def _make_security_handler(llm: LLMClient | None) -> Handler:
    """Create a security handler with LLM baked in."""

    async def handler(ctx: RunContext) -> NodeResult:
        agent = SecurityAgent(llm)
        return await agent.run(ctx)

    return handler


def _make_release_handler(llm: LLMClient | None) -> Handler:
    """Create a release handler (no-op, just approval gate)."""

    async def handler(ctx: RunContext) -> NodeResult:
        # Release node is just an approval gate - no LLM call needed
        return NodeResult(
            artifacts=[],
            tokens=0,
            cost_usd=0.0,
            summary="Release approved",
        )

    return handler


def build_pipeline(
    brownfield: bool, llm: LLMClient | None = None, skip_build: bool = False
) -> tuple[list[NodeSpec], dict[str, Handler]]:
    """Build the SDLC pipeline specifications and handlers.

    Args:
        brownfield: Whether to include the analysis node for brownfield projects.
        llm: LLM client to use for all agents.
        skip_build: Whether to skip build/compile steps.

    Returns:
        Tuple of (specs, handlers) where specs is a list of NodeSpec and
        handlers maps node_id to handler coroutine.
    """
    # Build all node specs
    specs: list[NodeSpec] = []

    # Requirements (always first)
    specs.append(_build_requirements_spec())

    # Analysis (brownfield only)
    if brownfield:
        specs.append(_build_analysis_spec())

    # Design
    specs.append(_build_design_spec(brownfield))

    # Implement, test_plan, docs (parallel after design)
    specs.append(_build_implement_spec())
    specs.append(_build_test_plan_spec())
    specs.append(_build_docs_spec())

    # Tests (after implement and test_plan)
    specs.append(_build_tests_spec())

    # Security (after implement, tests, docs)
    specs.append(_build_security_spec())

    # Release (after security, requires approval)
    specs.append(_build_release_spec())

    # Build handlers mapping with LLM baked in
    handlers: dict[str, Handler] = {
        "requirements": _make_requirements_handler(llm),
        "design": _make_design_handler(llm),
        "implement": _make_implement_handler(llm, skip_build=skip_build),
        "test_plan": _make_test_plan_handler(llm),
        "tests": _make_tests_handler(llm, skip_build=skip_build),
        "docs": _make_docs_handler(llm),
        "security": _make_security_handler(llm),
        "release": _make_release_handler(llm),
    }

    # Add analysis handler for brownfield
    if brownfield:
        handlers["analysis"] = _make_analysis_handler(llm)

    return specs, handlers


# For testing: allow injection of custom handlers
def build_pipeline_with_handlers(
    brownfield: bool,
    handlers: dict[str, Handler] | None = None,
    llm: LLMClient | None = None,
    skip_build: bool = False,
) -> tuple[list[NodeSpec], dict[str, Handler]]:
    """Build pipeline with optional custom handlers (for testing).

    Args:
        brownfield: Whether to include the analysis node.
        handlers: Optional custom handlers to override defaults.
        llm: LLM client for default handlers.
        skip_build: Whether to skip build/compile steps.

    Returns:
        Tuple of (specs, handlers).
    """
    specs, default_handlers = build_pipeline(brownfield, llm, skip_build=skip_build)

    if handlers:
        default_handlers.update(handlers)

    return specs, default_handlers
