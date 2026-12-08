"""Tests for the dependency graph."""

import pytest

from orchestrator.graph import Graph, GraphError
from orchestrator.models import NodeSpec, Status


def test_diamond_graph_layers() -> None:
    """Diamond graph (a->b,c->d) gives layers [[a],[b,c],[d]]."""
    specs = [
        NodeSpec(id="a", depends_on=[]),
        NodeSpec(id="b", depends_on=["a"]),
        NodeSpec(id="c", depends_on=["a"]),
        NodeSpec(id="d", depends_on=["b", "c"]),
    ]
    graph = Graph(specs)
    assert graph.layers() == [["a"], ["b", "c"], ["d"]]


def test_cycle_raises_error() -> None:
    """Cycle in graph raises GraphError."""
    specs = [
        NodeSpec(id="a", depends_on=["b"]),
        NodeSpec(id="b", depends_on=["a"]),
    ]
    with pytest.raises(GraphError, match="cycle"):
        Graph(specs)


def test_unknown_dependency_raises_error() -> None:
    """Unknown dependency raises GraphError."""
    specs = [
        NodeSpec(id="a", depends_on=["b"]),
    ]
    with pytest.raises(GraphError, match="unknown dependency"):
        Graph(specs)


def test_duplicate_id_raises_error() -> None:
    """Duplicate node id raises GraphError."""
    specs = [
        NodeSpec(id="a", depends_on=[]),
        NodeSpec(id="a", depends_on=[]),
    ]
    with pytest.raises(GraphError, match="duplicate"):
        Graph(specs)


def test_ready_nodes_all_deps_done() -> None:
    """ready_nodes returns only nodes with all deps DONE and status PENDING/STALE."""
    specs = [
        NodeSpec(id="a", depends_on=[]),
        NodeSpec(id="b", depends_on=["a"]),
        NodeSpec(id="c", depends_on=["a"]),
        NodeSpec(id="d", depends_on=["b", "c"]),
    ]
    graph = Graph(specs)

    # Nothing done yet, only a is ready
    statuses = {
        "a": Status.PENDING,
        "b": Status.PENDING,
        "c": Status.PENDING,
        "d": Status.PENDING,
    }
    assert graph.ready_nodes(statuses) == ["a"]

    # a is done, b and c are ready
    statuses["a"] = Status.DONE
    assert set(graph.ready_nodes(statuses)) == {"b", "c"}

    # b is done, c is still pending, d not ready yet
    statuses["b"] = Status.DONE
    assert graph.ready_nodes(statuses) == ["c"]

    # c is done, d is ready
    statuses["c"] = Status.DONE
    assert graph.ready_nodes(statuses) == ["d"]


def test_ready_nodes_skips_running_and_failed() -> None:
    """ready_nodes skips nodes that are RUNNING, FAILED, or DONE."""
    specs = [
        NodeSpec(id="a", depends_on=[]),
        NodeSpec(id="b", depends_on=["a"]),
    ]
    graph = Graph(specs)

    # a is RUNNING, b not ready
    statuses = {"a": Status.RUNNING, "b": Status.PENDING}
    assert graph.ready_nodes(statuses) == []

    # a is FAILED, b not ready
    statuses = {"a": Status.FAILED, "b": Status.PENDING}
    assert graph.ready_nodes(statuses) == []

    # a is DONE but b is already DONE, not ready
    statuses = {"a": Status.DONE, "b": Status.DONE}
    assert graph.ready_nodes(statuses) == []


def test_ready_nodes_includes_stale() -> None:
    """ready_nodes includes STALE nodes whose deps are DONE."""
    specs = [
        NodeSpec(id="a", depends_on=[]),
        NodeSpec(id="b", depends_on=["a"]),
    ]
    graph = Graph(specs)

    statuses = {"a": Status.DONE, "b": Status.STALE}
    assert graph.ready_nodes(statuses) == ["b"]


def test_downstream_transitive() -> None:
    """downstream returns transitive dependents."""
    specs = [
        NodeSpec(id="a", depends_on=[]),
        NodeSpec(id="b", depends_on=["a"]),
        NodeSpec(id="c", depends_on=["a"]),
        NodeSpec(id="d", depends_on=["b", "c"]),
    ]
    graph = Graph(specs)

    assert graph.downstream("a") == {"b", "c", "d"}
    assert graph.downstream("b") == {"d"}
    assert graph.downstream("c") == {"d"}
    assert graph.downstream("d") == set()
    assert graph.downstream("unknown") == set()


def test_layers_multiple_roots() -> None:
    """Graph with multiple roots has them in first layer."""
    specs = [
        NodeSpec(id="a", depends_on=[]),
        NodeSpec(id="b", depends_on=[]),
        NodeSpec(id="c", depends_on=["a", "b"]),
    ]
    graph = Graph(specs)
    layers = graph.layers()
    assert layers[0] == ["a", "b"]
    assert layers[1] == ["c"]


def test_layers_complex_dag() -> None:
    """Complex DAG with multiple branches."""
    specs = [
        NodeSpec(id="a", depends_on=[]),
        NodeSpec(id="b", depends_on=["a"]),
        NodeSpec(id="c", depends_on=["a"]),
        NodeSpec(id="d", depends_on=["b"]),
        NodeSpec(id="e", depends_on=["c"]),
        NodeSpec(id="f", depends_on=["d", "e"]),
    ]
    graph = Graph(specs)
    layers = graph.layers()
    assert layers == [["a"], ["b", "c"], ["d", "e"], ["f"]]
