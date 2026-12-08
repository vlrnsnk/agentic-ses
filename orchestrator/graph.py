"""Dependency graph for pipeline nodes."""

from collections import defaultdict, deque

from .models import NodeSpec, Status


class GraphError(Exception):
    """Raised when the graph specification is invalid."""

    pass


class Graph:
    """Directed acyclic graph of pipeline nodes."""

    def __init__(self, specs: list[NodeSpec]) -> None:
        """Build graph from node specs.

        Args:
            specs: List of node specifications.

        Raises:
            GraphError: If duplicate id, unknown dependency, or cycle detected.
        """
        self._specs = {spec.id: spec for spec in specs}
        self._adj: dict[str, set[str]] = defaultdict(set)
        self._rev_adj: dict[str, set[str]] = defaultdict(set)

        # Check for duplicate ids
        if len(self._specs) != len(specs):
            raise GraphError("duplicate node id")

        # Build adjacency lists and check for unknown dependencies
        for spec in specs:
            for dep in spec.depends_on:
                if dep not in self._specs:
                    raise GraphError(f"unknown dependency: {dep}")
                self._adj[dep].add(spec.id)
                self._rev_adj[spec.id].add(dep)

        # Check for cycles using Kahn's algorithm
        self._check_cycles()

    def _check_cycles(self) -> None:
        """Detect cycles using Kahn's topological sort."""
        in_degree = {node_id: len(self._rev_adj.get(node_id, set())) for node_id in self._specs}
        queue = deque([node_id for node_id, deg in in_degree.items() if deg == 0])
        visited = 0

        while queue:
            node = queue.popleft()
            visited += 1
            for succ in self._adj.get(node, set()):
                in_degree[succ] -= 1
                if in_degree[succ] == 0:
                    queue.append(succ)

        if visited != len(self._specs):
            raise GraphError("cycle detected")

    def layers(self) -> list[list[str]]:
        """Return topological layers of the graph.

        Each layer contains nodes that can run in parallel (all dependencies
        are in previous layers).

        Returns:
            List of layers, each a list of node ids (sorted for determinism).
        """
        in_degree = {node_id: len(self._rev_adj.get(node_id, set())) for node_id in self._specs}
        # Sort for deterministic ordering
        queue = deque(sorted(node_id for node_id, deg in in_degree.items() if deg == 0))
        layers: list[list[str]] = []

        while queue:
            layer_size = len(queue)
            layer: list[str] = []
            next_nodes: list[str] = []
            for _ in range(layer_size):
                node = queue.popleft()
                layer.append(node)
                for succ in sorted(self._adj.get(node, set())):
                    in_degree[succ] -= 1
                    if in_degree[succ] == 0:
                        next_nodes.append(succ)
            layers.append(layer)
            # Sort next layer nodes for deterministic ordering
            queue.extend(sorted(next_nodes))

        return layers

    def ready_nodes(self, statuses: dict[str, Status]) -> list[str]:
        """Return nodes that are ready to run.

        A node is ready if:
        - Its status is PENDING or STALE
        - All its dependencies have status DONE

        Args:
            statuses: Mapping of node_id to current Status.

        Returns:
            List of node ids ready to execute.
        """
        ready: list[str] = []
        for node_id, spec in self._specs.items():
            status = statuses.get(node_id, Status.PENDING)
            if status not in (Status.PENDING, Status.STALE):
                continue
            if all(statuses.get(dep) == Status.DONE for dep in spec.depends_on):
                ready.append(node_id)
        return ready

    def downstream(self, node_id: str) -> set[str]:
        """Return all transitive dependents of a node.

        Args:
            node_id: The node to find dependents for.

        Returns:
            Set of node ids that (transitively) depend on node_id.
        """
        if node_id not in self._specs:
            return set()

        result: set[str] = set()
        stack = list(self._adj.get(node_id, set()))
        while stack:
            current = stack.pop()
            if current not in result:
                result.add(current)
                stack.extend(self._adj.get(current, set()))
        return result
