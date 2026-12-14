"""El grafo del agente: nodos, aristas condicionales y compilación explícita.

    START → receive_question ─┬─(pregunta válida)─→ retrieve ─┬─(hay chunks)─→ generate ───→ END
                              │                               └─(0 chunks)──→ no_information → END
                              └─(vacía o larga)──→ invalid_question → END

`build_graph()` devuelve el `StateGraph` sin compilar; `compile_graph()` lo valida y lo compila con
el checkpointer que se le pase. La API compila una vez al arrancar (`create_app`). Compilar no
importa `knowledge_rag`: la API arranca sin la configuración del RAG.
"""

from collections.abc import Callable
from typing import Any, get_type_hints, is_typeddict

# LangSmith ya está apagado: lo hace `agent/__init__.py` antes de que este módulo importe langgraph.
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from agent import nodes
from agent.state import AgentState

RECEIVE_QUESTION = "receive_question"
RETRIEVE = "retrieve"
GENERATE = "generate"
NO_INFORMATION = "no_information"
INVALID_QUESTION = "invalid_question"
NODE_NAMES = (RECEIVE_QUESTION, RETRIEVE, GENERATE, NO_INFORMATION, INVALID_QUESTION)

Node = Callable[..., dict]
# Envuelve cada nodo antes de añadirlo (el trace de `agent.tracing`); por defecto, sin envoltorio.
NodeWrapper = Callable[[str, Node], Node]


class GraphStructureError(ValueError):
    """El grafo no se puede compilar: una arista a un nodo inexistente, un nodo inalcanzable, un estado
    mal tipado, etc."""


def _unwrapped(name: str, node: Node) -> Node:
    return node


def build_graph(load_rag: nodes.RagLoader = nodes.load_knowledge_rag, *, wrap: NodeWrapper = _unwrapped) -> StateGraph:
    """El grafo sin compilar. `load_rag` da los pasos del RAG (los tests pasan un doble)."""
    graph = StateGraph(AgentState)
    graph.add_node(RECEIVE_QUESTION, wrap(RECEIVE_QUESTION, nodes.receive_question))
    graph.add_node(RETRIEVE, wrap(RETRIEVE, nodes.make_retrieve(load_rag)))
    graph.add_node(GENERATE, wrap(GENERATE, nodes.make_generate(load_rag)))
    graph.add_node(NO_INFORMATION, wrap(NO_INFORMATION, nodes.no_information))
    graph.add_node(INVALID_QUESTION, wrap(INVALID_QUESTION, nodes.invalid_question))

    graph.add_edge(START, RECEIVE_QUESTION)
    graph.add_conditional_edges(
        RECEIVE_QUESTION, nodes.route_after_question, {RETRIEVE: RETRIEVE, INVALID_QUESTION: INVALID_QUESTION}
    )
    graph.add_conditional_edges(
        RETRIEVE, nodes.route_after_retrieve, {GENERATE: GENERATE, NO_INFORMATION: NO_INFORMATION}
    )
    graph.add_edge(GENERATE, END)
    graph.add_edge(NO_INFORMATION, END)
    graph.add_edge(INVALID_QUESTION, END)
    return graph


def compile_graph(graph: StateGraph | None = None, *, checkpointer: BaseCheckpointSaver | None = None) -> CompiledStateGraph:
    """Valida y compila. Falla con `GraphStructureError` ante un problema estructural.

    langgraph 1.3 ya rechaza una arista o un destino condicional hacia un nodo inexistente y un grafo
    sin entrada, pero compila un nodo que no está conectado y un estado que no es el del agente
    (`int`, `dict` o un TypedDict sin `chunks`): las dos cosas se comprueban aquí. La primera, sobre
    el grafo que dibuja el propio compilado (cada nodo, alcanzable desde START); la segunda, antes de
    compilar (el esquema del estado, con las mismas claves, tipos y claves obligatorias que
    `AgentState`).
    """
    graph = build_graph() if graph is None else graph
    _check_state_schema(graph.state_schema)
    try:
        compiled = graph.compile(checkpointer=checkpointer)
    except ValueError as error:
        raise GraphStructureError(f"el grafo del agente no compila: {error}") from error
    _check_every_node_is_on_a_path(compiled)
    return compiled


def _check_state_schema(schema: Any) -> None:
    """El estado que viaja entre los nodos es `AgentState`: un TypedDict con sus claves y sus tipos.

    Sin esta comprobación, un estado mal tipado compila y falla en mitad de una corrida (un nodo que
    escribe una clave que el estado no tiene: `InvalidUpdateError`) o no falla nunca (`dict`)."""
    name = getattr(schema, "__name__", repr(schema))
    if not is_typeddict(schema):
        raise GraphStructureError(f"el grafo del agente no compila: el estado {name} no es un TypedDict")
    try:
        hints = get_type_hints(schema)
    except NameError as error:
        raise GraphStructureError(f"el grafo del agente no compila: el estado {name} tiene un tipo sin definir ({error})") from error
    expected = get_type_hints(AgentState)
    problems = [f"falta {key!r}" for key in expected if key not in hints]
    problems += [f"sobra {key!r}" for key in hints if key not in expected]
    problems += [
        f"{key!r} es {hints[key]!r} y debe ser {expected[key]!r}"
        for key in expected if key in hints and hints[key] != expected[key]
    ]
    if not problems and schema.__required_keys__ != AgentState.__required_keys__:
        problems.append(f"las claves obligatorias deben ser {sorted(AgentState.__required_keys__)}")
    if problems:
        raise GraphStructureError(f"el grafo del agente no compila: el estado {name} no es AgentState ({'; '.join(problems)})")


def _check_every_node_is_on_a_path(compiled: CompiledStateGraph) -> None:
    """Cada nodo, alcanzable desde START. Un nodo sin aristas de salida no es un error: en langgraph
    termina la corrida (el grafo dibujado lo une a END)."""
    drawn = compiled.get_graph()
    forward: dict[str, set[str]] = {name: set() for name in drawn.nodes}
    for edge in drawn.edges:
        forward[edge.source].add(edge.target)
    from_start = _reachable(START, forward)
    for name in drawn.nodes:
        if name not in (START, END) and name not in from_start:
            raise GraphStructureError(f"el grafo del agente no compila: el nodo {name!r} no es alcanzable desde START")


def _reachable(origin: str, adjacency: dict[str, set[str]]) -> set[str]:
    seen = {origin}
    pending = [origin]
    while pending:
        for neighbour in adjacency.get(pending.pop(), ()):
            if neighbour not in seen:
                seen.add(neighbour)
                pending.append(neighbour)
    return seen


def mermaid(compiled: Any) -> str:
    """El diagrama Mermaid que dibuja langgraph del grafo compilado (`docs/agent/agent-design.md`)."""
    return str(compiled.get_graph().draw_mermaid())
