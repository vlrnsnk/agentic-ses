# Contracts (source of truth; do not deviate)

All artifact paths are relative to the run workdir (`workspaces/<run_id>/`).

```python
# orchestrator/hashing.py
def sha256_text(s: str) -> str: ...
def sha256_file(path: Path) -> str: ...

# orchestrator/models.py
class Status(str, Enum):
    PENDING="PENDING"; READY="READY"; RUNNING="RUNNING"; AWAITING_APPROVAL="AWAITING_APPROVAL"
    DONE="DONE"; FAILED="FAILED"; STALE="STALE"
class NodeSpec(BaseModel):
    id: str
    depends_on: list[str] = []
    max_retries: int = 2
    requires_approval: bool = False
    mutates: bool = False            # checkpoint before, rollback on failure
    entry_gates: list[str] = []      # "name:arg" strings
    exit_gates: list[str] = []
class Artifact(BaseModel): path: str; sha256: str; produced_by: str
class GateResult(BaseModel): ok: bool; reason: str = ""; pause: bool = False
class NodeResult(BaseModel):
    artifacts: list[Artifact] = []; tokens: int = 0; cost_usd: float = 0.0; summary: str = ""

# orchestrator/graph.py
class GraphError(Exception): ...
class Graph:
    def __init__(self, specs: list[NodeSpec]): ...        # raises GraphError: duplicate id, unknown dep, cycle
    def layers(self) -> list[list[str]]: ...               # topological layers
    def ready_nodes(self, statuses: dict[str, Status]) -> list[str]  # PENDING/STALE nodes whose deps are all DONE
    def downstream(self, node_id: str) -> set[str]: ...    # transitive dependents

# orchestrator/audit.py   (JSONL, hash chain)
class AuditLog:
    def __init__(self, path: Path): ...
    def append(self, *, run_id, node, decision, agent="", model="", input_hash="", output_hash="", tokens=0, cost_usd=0.0, detail="") -> dict
    def read_all(self) -> list[dict]
    def verify(self) -> bool
# record fields: ts, run_id, node, agent, model, input_hash, output_hash, tokens, cost_usd, decision, detail, prev_hash, hash
# decisions: started, passed, gate_failed, retry, rollback, safe_stop, approval_requested, approved, rejected, paused, replan, done
# non-retryable LLM errors (BadRequestError, AuthenticationError, PermissionDeniedError, NotFoundError)
# are wrapped in NonRetryableLLMError (retryable=False) and trigger immediate safe_stop with
# detail="non-retryable error: <message>", no retries, rollback if mutating node

# orchestrator/state.py
class NodeState(BaseModel): status: Status = Status.PENDING; attempts: int = 0; inputs: dict[str, str] = {}  # artifact path -> sha used
class RunState(BaseModel):
    run_id: str; nodes: dict[str, NodeState] = {}; artifacts: dict[str, Artifact] = {}
    lineage: list[dict] = []          # {"node","produced":[paths],"consumed":{path:sha}}
    cost_usd: float = 0.0; safe_stop: str | None = None; paused: str | None = None
    def save(self, path: Path) -> None   # atomic (tmp + os.replace)
    @staticmethod
    def load(path: Path) -> "RunState"
    def producers_of(self, path: str) -> list[str]   # nodes in lineage that produced path
    def consumers_of(self, path: str) -> list[str]   # nodes in lineage that consumed path

# orchestrator/context.py
@dataclass
class RunContext:
    run_id: str; workdir: Path; state: RunState; spec: NodeSpec; audit: AuditLog
    workspace: "Workspace"; llm: "LLMClient | None" = None
Handler = Callable[[RunContext], Awaitable[NodeResult]]

# orchestrator/gates.py
Gate = Callable[[RunContext, str], GateResult]
GATES: dict[str, Gate]   # artifact_exists, json_valid, no_open_questions, tests_passed, no_high_findings
def run_gates(ctx: RunContext, gate_specs: list[str]) -> list[GateResult]   # "name:arg" -> GATES[name](ctx, arg); unknown name -> failed GateResult

# orchestrator/policy.py
class PolicyViolation(BaseModel): rule: str; detail: str
def check_path(rel_path: str, workdir: Path) -> PolicyViolation | None      # blocks absolute, "..", .git/, .env
def scan_secrets(text: str) -> PolicyViolation | None
def check_command(cmd: str) -> PolicyViolation | None                        # denylist: rm -rf, git push --force, curl|sh, sudo
def scan_network(text: str) -> PolicyViolation | None                        # requests/urllib/HttpClient/socket/fetch( in generated code
def check_cost(spent: float, cap: float) -> PolicyViolation | None

# orchestrator/approvals.py
class ApprovalProvider(Protocol):
    def request(self, node_id: str, summary: str) -> bool: ...
class AutoApprove; class CliApproval; class FileApproval(dir: Path); class ReplayApproval(decisions: dict[str, bool])

# orchestrator/workspace.py
class Workspace:
    def __init__(self, root: Path): ...
    def init(self) -> None                         # git init + initial commit
    def write(self, rel_path: str, content: str) -> Artifact  # policy-checked, raises PolicyError
    def checkpoint(self, label: str) -> str        # commit all, return sha
    def rollback(self, sha: str) -> None           # git reset --hard + git clean -fd

# orchestrator/engine.py
class Engine:
    def __init__(self, specs, handlers: dict[str, Handler], workdir: Path, run_id: str,
                 approvals: ApprovalProvider, llm=None, cost_cap_usd: float = 3.0): ...
    async def run(self) -> RunState        # runs until done, paused, or safe-stopped
    async def run_node(self, node_id: str) -> bool

# orchestrator/llm/base.py
class LLMResponse(BaseModel): text: str; input_tokens: int; output_tokens: int; cost_usd: float; stop_reason: str = ""
class LLMClient(Protocol):
    def complete(self, *, system: str, user: str, model: str, max_tokens: int = 16000, thinking: bool = False) -> LLMResponse: ...

# orchestrator/llm/anthropic_client.py
class NonRetryableLLMError(Exception):
    """Raised when an LLM API error is non-retryable (4xx except 429).

    Attributes:
        message: Human-readable error message.
        status: HTTP status code.
        retryable: Always False for this exception.
    """
    def __init__(self, message: str, status: int) -> None: ...

# orchestrator/agents/analysis.py
class AnalysisOutput(BaseModel):
    impacted_files: list[str] = []      # EXISTING files that will be modified (must exist in workspace)
    new_files: list[str] = []           # Files that do not exist yet and will be created
    impacted_apis: list[str] = []
    data_flows: list[str] = []
    risks: list[str] = []

# orchestrator/agents/base.py
class Agent:
    name: str; prompt_file: str; output_model: type[BaseModel]; model: str
    def build_user_prompt(self, ctx: RunContext) -> str
    async def run(self, ctx: RunContext) -> NodeResult   # call LLM, validate JSON, write artifacts
```

Pipeline node ids: requirements, [analysis], design, implement, test_plan, tests, docs, security, release.
DAG: requirements -> [analysis ->] design -> (implement || test_plan) -> (tests || docs) -> security -> release (requires_approval).
Haiku model string: `claude-haiku-5-5`.
