"""Tests unitarios de las tools del agente (Hito 8, Parte 2), sin red ni servicios: los lectores son dobles.

Corre con el venv de `services/api`, el único con `langgraph`:

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_agent_tools.py

Cubre el timeout de cada llamada (`call_with_timeout`, `TOOL_TIMEOUT_SECONDS = 3`), los contratos
de entrada y salida, las dos tools (`lookup_incidents`, `lookup_inventory`), sus nodos (salida tipada,
causas del fallback y timeout), las respuestas sin LLM (`compose_tool_answer`, `tool_fallback`) y la
unión con el RAG (`combine_answers`), el enrutador (`agent.router`: la validación determinista de la
decisión del modelo y su vuelta a la ruta de la Parte 1) y las rutas nuevas del grafo, con un modelo
del enrutador doble. Los adaptadores sobre los servicios reales se prueban en
`services/api/tests/test_agent_readers.py`.
"""

import json
import threading
import time
from uuid import UUID, uuid4

import pytest
from nexova_shared.incidents import BRANCH_LABELS, IncidentStatus

from agent import answers, cli, nodes, router, tools
from agent.graph import build_graph, compile_graph
from agent.runner import build_runner
from agent.tracing import TRACE_VERSION
from agent.tools import (
    LOOKUP_LIMIT_DEFAULT,
    LOOKUP_LIMIT_MAX,
    TOOL_TIMEOUT_SECONDS,
    IncidentQuery,
    InventoryQuery,
    ToolTimeoutError,
    bounded_limit,
    call_with_timeout,
    lookup_incidents,
    lookup_inventory,
    product_matches,
)


# --- Timeout -----------------------------------------------------------------------------------


def test_the_tool_timeout_is_explicit_and_numeric() -> None:
    assert TOOL_TIMEOUT_SECONDS == 3
    assert isinstance(TOOL_TIMEOUT_SECONDS, int)


def test_a_call_within_the_limit_returns_its_value() -> None:
    assert call_with_timeout(lambda: {"found": True}, timeout=1) == {"found": True}


def test_an_error_within_the_limit_is_raised_unchanged() -> None:
    def failing() -> None:
        raise ConnectionError("servicio caído (simulado)")

    with pytest.raises(ConnectionError, match="simulado"):
        call_with_timeout(failing, timeout=1)


def test_a_slow_call_is_abandoned_after_the_real_limit_of_3_seconds() -> None:
    release = threading.Event()
    started = time.perf_counter()
    with pytest.raises(ToolTimeoutError):
        call_with_timeout(lambda: release.wait(30))
    elapsed = time.perf_counter() - started
    release.set()
    assert TOOL_TIMEOUT_SECONDS <= elapsed < TOOL_TIMEOUT_SECONDS + 0.5


def test_the_abandoned_thread_is_a_daemon_so_it_does_not_hold_the_process() -> None:
    release = threading.Event()
    with pytest.raises(ToolTimeoutError):
        call_with_timeout(lambda: release.wait(30), timeout=0.05)
    (abandoned,) = [thread for thread in threading.enumerate() if thread.name == "agent-tool"]
    assert abandoned.daemon
    release.set()
    abandoned.join(1)


def test_a_timeout_is_a_timeout_error() -> None:
    assert issubclass(ToolTimeoutError, TimeoutError)


# --- Contratos -----------------------------------------------------------------------------------


def test_the_incident_record_has_the_api_fields_and_no_description() -> None:
    assert set(tools.IncidentRecord.__annotations__) == {
        "id", "title", "category", "status", "origin", "branch", "created_at", "updated_at"}
    assert "description" not in tools.IncidentRecord.__annotations__


def test_the_stock_record_has_the_stock_fields_of_asset_read() -> None:
    assert set(tools.StockRecord.__annotations__) == {"id", "sku", "name", "category", "office", "current_stock"}


def test_each_reader_protocol_only_declares_reads() -> None:
    def methods(protocol: type) -> set[str]:
        return {name for name, value in vars(protocol).items() if callable(value) and not name.startswith("_")}

    assert methods(tools.IncidentReader) == {"get", "find"}
    assert methods(tools.InventoryReader) == {"get", "all"}


# --- Lectores dobles (datos ficticios con la forma de los contratos) ---------------------------

OPEN_ID = "91fa0c77-0000-4000-8000-000000000001"
WORKING_ID = "5fcb8779-0000-4000-8000-000000000002"


def incident(id_: str, status: str, created: str, title: str = "Incidencia ficticia") -> dict:
    return {"id": id_, "title": title, "category": "technical_failure", "status": status, "origin": "customer",
            "branch": "central", "created_at": created, "updated_at": created}


INCIDENTS = [incident(WORKING_ID, "in_progress", "2026-08-28T00:00:00+00:00", "Incidencia ficticia en curso"),
             incident(OPEN_ID, "open", "2026-08-01T00:00:00+00:00", "Incidencia ficticia abierta")]
PRODUCTS = [
    {"id": 1, "sku": "TEST-IT-001", "name": 'Portátil 14" de prueba', "category": "hardware", "office": "Valencia", "current_stock": 13},
    {"id": 4, "sku": "TEST-PER-002", "name": "Hub USB-C de prueba", "category": "peripherals", "office": "Miami", "current_stock": 7},
    {"id": 5, "sku": "TEST-OFF-001", "name": "Resma de papel de prueba", "category": "office_supplies", "office": "Valencia", "current_stock": 0},
]


class FakeIncidents:
    def __init__(self, *, delay: float = 0.0, error: BaseException | None = None) -> None:
        self.delay, self.error, self.calls = delay, error, []

    def get(self, incident_id: UUID) -> dict | None:
        self.calls.append(("get", str(incident_id)))
        self._wait()
        return next((dict(record) for record in INCIDENTS if record["id"] == str(incident_id)), None)

    def find(self, *, status=None, category=None, origin=None, branch=None) -> list[dict]:
        self.calls.append(("find", status, category, origin, branch))
        self._wait()
        return [dict(record) for record in INCIDENTS if status in (None, record["status"])]

    def _wait(self) -> None:
        if self.error is not None:
            raise self.error
        time.sleep(self.delay)


class FakeInventory:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def get(self, product_id: int) -> dict | None:
        self.calls.append(("get", product_id))
        return next((dict(record) for record in PRODUCTS if record["id"] == product_id), None)

    def all(self) -> list[dict]:
        self.calls.append(("all",))
        return [dict(record) for record in PRODUCTS]


def incident_query(**values: object) -> IncidentQuery:
    base = {"incident_id": None, "id_prefix": None, "status": None, "category": None, "origin": None, "branch": None,
            "limit": LOOKUP_LIMIT_DEFAULT}
    return IncidentQuery(**(base | values))  # type: ignore[typeddict-item]


def inventory_query(**values: object) -> InventoryQuery:
    return InventoryQuery(**({"product_id": None, "product": None, "limit": LOOKUP_LIMIT_DEFAULT} | values))  # type: ignore[typeddict-item]


def state_with(**route: object) -> dict:
    base = {"sources": ["incidents"], "incident_query": None, "inventory_query": None, "knowledge_question": None,
            "fallback": False, "fallback_reason": None, "discarded": []}
    return {"run_id": "run-test", "question": "pregunta", "route": base | route}


# --- lookup_incidents y lookup_inventory -------------------------------------------------------


def test_lookup_incidents_by_id_reads_get_once() -> None:
    reader = FakeIncidents()
    output = lookup_incidents(reader, incident_query(incident_id=OPEN_ID))
    assert (output["found"], output["total"], [record["id"] for record in output["incidents"]]) == (True, 1, [OPEN_ID])
    assert reader.calls == [("get", OPEN_ID)]


def test_lookup_incidents_by_an_unknown_id_is_not_found() -> None:
    assert lookup_incidents(FakeIncidents(), incident_query(incident_id=str(uuid4()))) == {
        "found": False, "total": 0, "incidents": []}


def test_lookup_incidents_by_prefix_filters_the_listing() -> None:
    output = lookup_incidents(FakeIncidents(), incident_query(id_prefix="91FA0C77"))
    assert [record["id"] for record in output["incidents"]] == [OPEN_ID]


def test_lookup_incidents_by_filters_counts_all_and_returns_up_to_the_limit() -> None:
    reader = FakeIncidents()
    output = lookup_incidents(reader, incident_query(limit=1))
    assert (output["total"], len(output["incidents"])) == (2, 1)
    assert reader.calls == [("find", None, None, None, None)]


@pytest.mark.parametrize(("value", "expected"), [(3, 3), (50, LOOKUP_LIMIT_MAX), (0, LOOKUP_LIMIT_DEFAULT),
                                                 (-1, LOOKUP_LIMIT_DEFAULT), (True, LOOKUP_LIMIT_DEFAULT), ("5", LOOKUP_LIMIT_DEFAULT)])
def test_the_limit_is_bounded(value: object, expected: int) -> None:
    assert bounded_limit(value) == expected


@pytest.mark.parametrize(("text", "sku"), [("hub USB-C", "TEST-PER-002"), ("hubs usb", "TEST-PER-002"),
                                           ("portátiles", "TEST-IT-001"), ("PORTATIL", "TEST-IT-001"),
                                           ("test-off-001", "TEST-OFF-001"), ("resma de papel", "TEST-OFF-001")])
def test_a_product_is_found_by_name_or_sku(text: str, sku: str) -> None:
    assert [record["sku"] for record in PRODUCTS if product_matches(text, record)] == [sku]  # type: ignore[arg-type]


@pytest.mark.parametrize("text", ["impresora", "", "de la", "hub impresora"])
def test_a_product_that_is_not_there_matches_nothing(text: str) -> None:
    assert [record for record in PRODUCTS if product_matches(text, record)] == []  # type: ignore[arg-type]


def test_lookup_inventory_by_id_and_by_text() -> None:
    reader = FakeInventory()
    assert lookup_inventory(reader, inventory_query(product_id=4))["products"][0]["current_stock"] == 7
    assert lookup_inventory(reader, inventory_query(product="hub"))["total"] == 1
    assert lookup_inventory(reader, inventory_query(product_id=99)) == {"found": False, "total": 0, "products": []}
    assert reader.calls == [("get", 4), ("all",), ("get", 99)]


# --- Nodos: resultado tipado, causas y timeout ------------------------------------------------


def test_the_incident_node_stores_the_typed_output() -> None:
    update = nodes.make_lookup_incidents(FakeIncidents())(state_with(incident_query=incident_query(incident_id=OPEN_ID)))
    result = update["tool_result"]
    assert (result["tool"], result["cause"], result["error_class"]) == ("incidents", None, None)
    assert result["input"]["incident_id"] == OPEN_ID and result["output"]["total"] == 1
    assert nodes.route_after_lookup(update) == "compose_tool_answer"


def test_an_unknown_id_is_not_found_and_goes_to_the_fallback() -> None:
    update = nodes.make_lookup_incidents(FakeIncidents())(state_with(incident_query=incident_query(incident_id=str(uuid4()))))
    assert update["tool_result"]["cause"] == "not_found"
    assert nodes.route_after_lookup(update) == "tool_fallback"


def test_filters_without_matches_are_an_answer_not_a_failure() -> None:
    update = nodes.make_lookup_incidents(FakeIncidents())(state_with(incident_query=incident_query(status="discarded")))
    assert update["tool_result"]["cause"] is None
    assert update["tool_result"]["output"] == {"found": False, "total": 0, "incidents": []}


def test_a_discarded_reference_is_no_reference_without_calling_the_reader() -> None:
    reader = FakeIncidents()
    update = nodes.make_lookup_incidents(reader)(state_with(incident_query=None))
    assert (update["tool_result"]["cause"], update["tool_result"]["input"]) == ("no_reference", None)
    assert reader.calls == []


def test_a_failing_service_is_unavailable_with_its_class() -> None:
    update = nodes.make_lookup_incidents(FakeIncidents(error=ConnectionError("caído (simulado)")))(
        state_with(incident_query=incident_query(incident_id=OPEN_ID)))
    assert (update["tool_result"]["cause"], update["tool_result"]["error_class"]) == ("unavailable", "ConnectionError")
    assert "simulado" not in str(update)


def test_without_a_reader_the_tool_is_unavailable() -> None:
    update = nodes.make_lookup_inventory(None)(state_with(inventory_query=inventory_query(product="hub")))
    assert (update["tool_result"]["cause"], update["tool_result"]["error_class"]) == ("unavailable", "ToolNotConfiguredError")


def test_a_slow_service_times_out_and_the_node_returns() -> None:
    started = time.perf_counter()
    update = nodes.make_lookup_incidents(FakeIncidents(delay=2), timeout=0.2)(
        state_with(incident_query=incident_query(incident_id=OPEN_ID)))
    assert time.perf_counter() - started < 1
    assert (update["tool_result"]["cause"], update["tool_result"]["error_class"]) == ("timeout", "ToolTimeoutError")


def test_a_product_that_does_not_exist_is_not_found() -> None:
    update = nodes.make_lookup_inventory(FakeInventory())(state_with(inventory_query=inventory_query(product="impresora")))
    assert update["tool_result"]["cause"] == "not_found"


# --- Respuestas sin LLM -----------------------------------------------------------------------


def _compose(update: dict) -> str:
    return nodes.compose_tool_answer(update)["answer"]


def test_the_incident_answer_has_the_status_of_the_tool_and_its_source() -> None:
    update = nodes.make_lookup_incidents(FakeIncidents())(state_with(incident_query=incident_query(incident_id=OPEN_ID)))
    text = _compose(update)
    assert f"La incidencia {OPEN_ID}" in text and "estado «open»" in text
    assert "Categoría: technical_failure" in text and "Origen: customer" in text
    assert "Sucursal: Central — Sede Valencia" in text and "Creada: 2026-08-01 00:00 UTC" in text
    assert text.endswith("Fuentes: gestor de incidencias")


def test_a_listing_says_how_many_and_shows_each_status() -> None:
    update = nodes.make_lookup_incidents(FakeIncidents())(state_with(incident_query=incident_query(limit=1)))
    text = _compose(update)
    assert text.startswith("Hay 2 incidencias (muestro las 1 más recientes):")
    assert f"{WORKING_ID} («Incidencia ficticia en curso»): estado «in_progress»" in text


def test_a_listing_says_which_filters_it_applied_so_an_unsupported_one_is_not_hidden() -> None:
    """«¿Cuántas hay en Madrid?»: Madrid no es una sucursal del gestor; la respuesta no puede pasar por filtrada."""
    everything = _compose(nodes.make_lookup_incidents(FakeIncidents())(state_with(incident_query=incident_query())))
    assert "Filtros aplicados: ninguno. El gestor solo filtra por estado, categoría, origen y sucursal." in everything
    by_status = _compose(nodes.make_lookup_incidents(FakeIncidents())(state_with(incident_query=incident_query(status="open"))))
    assert "Filtros aplicados: estado «open»." in by_status  # también con un solo resultado
    by_id = _compose(nodes.make_lookup_incidents(FakeIncidents())(state_with(incident_query=incident_query(incident_id=OPEN_ID))))
    assert "Filtros aplicados" not in by_id


def test_filters_without_matches_say_so() -> None:
    update = nodes.make_lookup_incidents(FakeIncidents())(state_with(incident_query=incident_query(status="discarded")))
    assert _compose(update) == ("No hay ninguna incidencia con estado «discarded» en el gestor de incidencias ahora "
                                "mismo.\n\nFiltros aplicados: estado «discarded». El gestor solo filtra por estado, "
                                "categoría, origen y sucursal.\n\nFuentes: gestor de incidencias")


def test_the_stock_answer_has_the_stock_of_the_tool() -> None:
    update = nodes.make_lookup_inventory(FakeInventory())(state_with(inventory_query=inventory_query(product="hub usb-c")))
    assert _compose(update) == ("Del producto «Hub USB-C de prueba» (SKU TEST-PER-002, oficina Miami) hay 7 unidades "
                                "en stock ahora mismo.\n\nFuentes: inventario")
    empty = nodes.make_lookup_inventory(FakeInventory())(state_with(inventory_query=inventory_query(product="resma")))
    assert "no queda stock (0 unidades)" in _compose(empty)


STATUSES = [status.value for status in IncidentStatus]


@pytest.mark.parametrize("cause", ["timeout", "unavailable", "not_found", "no_reference"])
@pytest.mark.parametrize("tool", ["incidents", "inventory"])
def test_every_fallback_is_fixed_honest_and_never_states_a_status_or_stock(tool: str, cause: str) -> None:
    update = nodes.tool_fallback({"run_id": "r", "question": "q", "tool_result": {
        "tool": tool, "input": None, "output": None, "cause": cause, "error_class": None}})
    text = update["answer"]
    assert update["outcome"] == "tool_fallback" and update["tool_answer"] == text
    assert text.startswith(answers.FALLBACK_ANSWERS[tool][cause])  # type: ignore[index]
    assert not any(status in text for status in STATUSES)
    assert "unidad" not in text
    confirmed = cause == "not_found"
    assert text.endswith(f"Fuentes: {answers.SOURCE_LABELS[tool]}" if confirmed else "Fuentes: ninguna")  # type: ignore[index]


def test_the_incident_fallbacks_say_what_the_brief_asks() -> None:
    assert answers.FALLBACK_ANSWERS["incidents"]["timeout"].startswith(
        "No he podido confirmar el estado de esa incidencia ahora mismo")
    assert answers.FALLBACK_ANSWERS["incidents"]["not_found"].startswith(
        "No encuentro ninguna incidencia con ese identificador")


# --- Unión con el RAG -------------------------------------------------------------------------

RAG_ANSWER = ("Ofrecemos garantía de reemplazo gratuito (respuesta ficticia).\n\nFuentes:\n"
              "- pricing-model › Modelo de Tarifas › Headhunting")


def test_combine_puts_the_tool_first_and_merges_the_sources() -> None:
    tool = answers.with_sources("La incidencia X está en estado «open».", ["gestor de incidencias"])
    assert answers.combine(tool, RAG_ANSWER) == (
        "La incidencia X está en estado «open».\n\nOfrecemos garantía de reemplazo gratuito (respuesta ficticia)."
        "\n\nFuentes:\n- gestor de incidencias\n- pricing-model › Modelo de Tarifas › Headhunting")


def test_combine_after_a_fallback_keeps_only_the_knowledge_sources() -> None:
    text = answers.combine(answers.fallback_answer("incidents", "timeout"), RAG_ANSWER)
    assert text.endswith("Fuentes:\n- pricing-model › Modelo de Tarifas › Headhunting")
    assert "Fuentes: ninguna" not in text


def test_combine_with_no_sources_at_all_says_none() -> None:
    from agent.state import NO_INFORMATION_ANSWER  # noqa: PLC0415

    assert answers.combine(answers.fallback_answer("incidents", "unavailable"), NO_INFORMATION_ANSWER).endswith(
        "Fuentes: ninguna")


def test_the_combine_node_ends_as_tool_fallback_when_the_tool_failed() -> None:
    state = {"run_id": "r", "question": "q", "answer": RAG_ANSWER, "outcome": "answered",
             "tool_answer": answers.fallback_answer("incidents", "timeout"),
             "tool_result": {"tool": "incidents", "input": None, "output": None, "cause": "timeout", "error_class": "ToolTimeoutError"}}
    assert nodes.combine_answers(state)["outcome"] == "tool_fallback"
    state["tool_result"]["cause"] = None
    assert nodes.combine_answers(state)["outcome"] == "answered"


def test_the_rag_receives_the_knowledge_part_of_a_mixed_question() -> None:
    assert nodes.knowledge_question(state_with(knowledge_question="¿Qué garantía tenéis?")) == "¿Qué garantía tenéis?"
    assert nodes.knowledge_question(state_with()) == "pregunta"
    assert nodes.knowledge_question({"run_id": "r", "question": "original"}) == "original"


# --- Enrutador: validación determinista de la decisión del modelo ------------------------------

QUESTION_WITH_ID = f"¿En qué estado está la incidencia {OPEN_ID}?"
WITHOUT_REFERENCE = "¿Cuánto cuesta un headhunting?"


def model_returning(payload: object) -> router.RouteModel:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return lambda question: text


def decide(payload: object, question: str = QUESTION_WITH_ID) -> dict:
    return router.decide(question, model_returning(payload))


def incidents_payload(**arguments: object) -> dict:
    return {"sources": ["incidents"], "incidents": arguments, "inventory": None, "knowledge_question": None}


def test_a_status_question_is_routed_to_the_incident_tool_with_the_literal_id() -> None:
    decision = decide(incidents_payload(incident_id=OPEN_ID.upper()))
    assert decision["sources"] == ["incidents"] and decision["router_fallback"] is False
    assert decision["incident_query"] == {"incident_id": OPEN_ID, "id_prefix": None, "status": None, "category": None,
                                          "origin": None, "branch": None, "limit": LOOKUP_LIMIT_DEFAULT}
    assert decision["discarded"] == []


def test_an_id_that_is_not_in_the_question_is_discarded_and_nothing_is_listed() -> None:
    invented = str(uuid4())
    decision = decide(incidents_payload(incident_id=invented, status="open"))
    assert decision["sources"] == ["incidents"]
    assert decision["incident_query"] is None  # → no_reference: nunca un listado de otras incidencias
    assert decision["discarded"] == [f"referencia que no está en la pregunta: {invented}"]


def test_a_reference_that_is_not_a_uuid_or_a_prefix_is_discarded() -> None:
    decision = decide(incidents_payload(incident_id="482"), "¿En qué estado está el ticket 482?")
    assert decision["incident_query"] is None
    assert decision["discarded"] == ["referencia que no es un UUID ni un prefijo de 8 hexadecimales: 482"]


def test_a_prefix_is_accepted_even_in_the_id_field_and_a_full_id_even_in_the_prefix_field() -> None:
    short = decide(incidents_payload(incident_id="91fa0c77"), "¿Y la incidencia 91fa0c77?")["incident_query"]
    assert (short["incident_id"], short["id_prefix"]) == (None, "91fa0c77")
    full = decide(incidents_payload(id_prefix=OPEN_ID))["incident_query"]
    assert (full["incident_id"], full["id_prefix"]) == (OPEN_ID, None)


def test_a_uuid_without_hyphens_is_the_same_reference() -> None:
    plain = OPEN_ID.replace("-", "")
    decision = decide(incidents_payload(id_prefix=plain), f"¿En qué estado está la incidencia {plain}?")
    assert decision["incident_query"]["incident_id"] == OPEN_ID and decision["discarded"] == []
    state, _ = graph_run(incidents_payload(id_prefix=plain), f"¿En qué estado está la {plain}?", incidents=FakeIncidents())
    assert state["outcome"] == "answered" and "estado «open»" in state["answer"]


def test_a_prefix_without_hyphens_finds_the_incident() -> None:
    prefix = OPEN_ID.replace("-", "")[:12]
    output = tools.lookup_incidents(FakeIncidents(), incident_query(id_prefix=prefix))
    assert [record["id"] for record in output["incidents"]] == [OPEN_ID]


def test_a_reference_wins_over_the_filters_so_an_existing_incident_is_never_not_found() -> None:
    """«¿Está resuelta la 91fa0c77?» con `status=resolved` del modelo: la incidencia existe y está abierta."""
    question = "¿Está resuelta la incidencia 91fa0c77?"
    payload = incidents_payload(id_prefix="91fa0c77", status="resolved", branch="miami_office")
    query = decide(payload, question)["incident_query"]
    assert (query["id_prefix"], query["status"], query["branch"]) == ("91fa0c77", None, None)
    state, _ = graph_run(payload, question, incidents=FakeIncidents())
    assert state["outcome"] == "answered" and f"La incidencia {OPEN_ID}" in state["answer"] and "«open»" in state["answer"]


def test_a_prefix_shorter_than_8_hex_characters_is_discarded() -> None:
    decision = decide(incidents_payload(id_prefix="91fa0c7"), "¿Y la 91fa0c7?")
    assert decision["incident_query"] is None and len(decision["discarded"]) == 1


def test_a_filter_outside_the_vocabulary_is_discarded_and_the_rest_is_kept() -> None:
    decision = decide(incidents_payload(status="cerrada", category="SLA_BREACH", branch="madrid"), "¿Qué SLA están cerradas?")
    query = decision["incident_query"]
    assert (query["status"], query["category"], query["branch"]) == (None, "sla_breach", None)
    assert decision["discarded"] == ["status fuera del vocabulario: cerrada", "branch fuera del vocabulario: madrid"]
    # «cerrada» se cita como está en la pregunta; «madrid» no está en ella, así que no se cita.
    assert decision["unsupported_filters"] == [{"filter": "status", "value": "cerrada"}, {"filter": "branch", "value": None}]


# --- Filtros que el gestor no tiene ------------------------------------------------------------

MADRID = "¿Cuántas incidencias hay en la sucursal de Madrid?"
BRANCHES_TEXT = "Las sucursales son: Central — Sede Valencia, Valencia — Operaciones, Miami Office y Remoto (empleado sin sede fija)."


def test_an_unsupported_filter_alone_neither_lists_nor_counts_and_says_what_exists() -> None:
    reader = FakeIncidents()
    state, rag = graph_run(incidents_payload(branch="madrid"), MADRID, incidents=reader)
    assert state["answer"] == ("El gestor de incidencias no tiene la sucursal «Madrid». " + BRANCHES_TEXT
                               + "\n\nFuentes: ninguna")
    assert (state["outcome"], state["tool_result"]["cause"]) == ("tool_fallback", "unsupported_filter")
    assert state["tool_result"]["input"] is None and reader.calls == [] and rag.calls == []
    assert all(label in state["answer"] for label in BRANCH_LABELS.values())  # etiquetas de nexova_shared


def test_an_applied_filter_plus_a_discarded_one_starts_by_what_it_could_not_filter() -> None:
    question = "¿Cuántas incidencias abiertas hay en la sucursal de Madrid?"
    reader = FakeIncidents()
    state, _ = graph_run(incidents_payload(status="open", branch="Madrid"), question, incidents=reader)
    answer = state["answer"]
    assert answer.startswith("No he podido filtrar por «Madrid»: el gestor de incidencias no tiene esa sucursal. " + BRANCHES_TEXT)
    assert state["outcome"] == "answered" and state["tool_result"]["cause"] is None and reader.calls
    assert answer.index("No he podido filtrar") < answer.index("Con el resto de criterios") < answer.index(OPEN_ID)
    assert WORKING_ID not in answer and "Filtros aplicados: estado «open»." in answer
    assert answer.endswith("Fuentes: gestor de incidencias")


def test_an_applied_filter_without_matches_still_starts_by_the_discarded_one() -> None:
    state, _ = graph_run(incidents_payload(status="discarded", branch="Madrid"), "¿Hay descartadas en Madrid?",
                         incidents=FakeIncidents())
    assert state["answer"].startswith("No he podido filtrar por «Madrid»")
    assert "No hay ninguna incidencia con estado «discarded»" in state["answer"]


def test_a_criterion_without_a_filter_of_its_own_is_unsupported_too() -> None:
    """«Urgentes» no es ningún valor de ningún filtro: el total tampoco responde a eso."""
    reader = FakeIncidents()
    state, _ = graph_run(incidents_payload(unsupported=["urgentes"]), "¿Hay incidencias urgentes?", incidents=reader)
    assert state["answer"] == ("El gestor de incidencias no permite filtrar por «urgentes»: solo filtra por estado, "
                               "categoría, origen y sucursal.\n\nFuentes: ninguna")
    assert state["tool_result"]["cause"] == "unsupported_filter" and reader.calls == []


def test_a_value_that_is_not_in_the_question_is_never_quoted() -> None:
    """El texto del modelo no entra en la respuesta: solo se cita lo que escribió el usuario."""
    state, _ = graph_run(incidents_payload(status="texto del modelo", unsupported="otro texto del modelo"),
                         "¿Qué incidencias están cerradas?", incidents=FakeIncidents())
    assert "del modelo" not in state["answer"]
    assert state["answer"].startswith("El gestor de incidencias no tiene ese estado. Los estados son: open, in_progress, "
                                      "resolved y discarded.")


def test_the_same_unsupported_criterion_is_said_once() -> None:
    decision = decide(incidents_payload(branch="Madrid", unsupported=["Madrid", " madrid "]), MADRID)
    assert decision["unsupported_filters"] == [{"filter": "branch", "value": "Madrid"}]


def test_the_label_of_a_branch_is_its_value() -> None:
    for branch, label in BRANCH_LABELS.items():
        decision = decide(incidents_payload(branch=label), f"¿Qué incidencias hay en {label}?")
        assert decision["incident_query"]["branch"] == branch.value and decision["unsupported_filters"] == []


@pytest.mark.parametrize(("place", "branch"), [("Miami", "miami_office"), ("Remoto", "remote"), ("Valencia", None), ("Madrid", None)])
def test_part_of_a_label_is_a_branch_only_when_it_names_exactly_one(place: str, branch: str | None) -> None:
    """«Valencia» está en dos sucursales: no se elige una por el usuario, se le dicen las que hay."""
    decision = decide(incidents_payload(branch=place), f"¿Cuántas incidencias hay en {place}?")
    if branch is None:
        assert decision["incident_query"] is None
        assert decision["unsupported_filters"] == [{"filter": "branch", "value": place}]
    else:
        assert decision["incident_query"]["branch"] == branch and decision["unsupported_filters"] == []


def test_a_listing_without_any_criterion_still_counts_everything() -> None:
    state, _ = graph_run(incidents_payload(), "¿Cuántas incidencias hay?", incidents=FakeIncidents())
    assert state["answer"].startswith("Hay 2 incidencias") and state["route"]["unsupported_filters"] == []


def test_a_reference_makes_an_unsupported_filter_irrelevant() -> None:
    state, _ = graph_run(incidents_payload(id_prefix="91fa0c77", branch="Madrid"), "¿La 91fa0c77 es de Madrid?",
                         incidents=FakeIncidents())
    assert state["route"]["unsupported_filters"] == [] and state["answer"].startswith(f"La incidencia {OPEN_ID}")


def test_a_mixed_question_with_an_unsupported_filter_still_answers_the_knowledge_part() -> None:
    payload = {"sources": ["incidents", "knowledge"], "incidents": {"branch": "Madrid"}, "knowledge_question": "¿Qué garantía tenéis?"}
    state, rag = graph_run(payload, "¿Cuántas incidencias hay en Madrid y qué garantía tenéis?", incidents=FakeIncidents())
    assert state["answer"].startswith("El gestor de incidencias no tiene la sucursal «Madrid».") and len(rag.calls) == 2
    assert state["outcome"] == "tool_fallback" and "garantía de reemplazo" in state["answer"]


def test_filters_alone_are_a_listing_with_a_bounded_limit() -> None:
    query = decide(incidents_payload(status="in_progress", limit=99), "¿Qué incidencias siguen en curso?")["incident_query"]
    assert (query["incident_id"], query["status"], query["limit"]) == (None, "in_progress", LOOKUP_LIMIT_MAX)


def test_the_vocabulary_of_the_filters_comes_from_nexova_shared() -> None:
    assert router.FILTER_VOCABULARIES["status"] == tuple(status.value for status in IncidentStatus)
    for values in router.FILTER_VOCABULARIES.values():
        assert ", ".join(values) in router.SYSTEM_PROMPT


@pytest.mark.parametrize(("raw", "reason"), [
    ("no es JSON", "invalid_json"),
    ('{"sources": "incidents"}', "invalid_schema"),
    ('{"incidents": {}}', "invalid_schema"),
    ('{"sources": []}', "sin fuentes"),
    ('{"sources": ["crm"]}', "sin fuentes"),
])
def test_an_unusable_answer_without_a_reference_falls_back_to_the_knowledge_route(raw: str, reason: str) -> None:
    decision = decide(raw, WITHOUT_REFERENCE)
    assert (decision["sources"], decision["router_fallback"], decision["fallback_reason"]) == (["knowledge"], True, reason)
    assert decision["fallback_rule"] == "knowledge"
    assert decision["incident_query"] is None and decision["inventory_query"] is None


def failing_model(question: str) -> str:
    raise ConnectionError("gateway caído (simulado)")


def test_a_failing_model_without_a_reference_falls_back_to_the_knowledge_route() -> None:
    decision = router.decide(WITHOUT_REFERENCE, failing_model)
    assert (decision["sources"], decision["incident_query"]) == (["knowledge"], None)
    assert (decision["router_fallback"], decision["fallback_reason"], decision["fallback_rule"]) == (
        True, "model_error: ConnectionError", "knowledge")
    assert "simulado" not in json.dumps(decision)


@pytest.mark.parametrize(("reference", "incident_id", "id_prefix"), [
    (OPEN_ID, OPEN_ID, None),
    (OPEN_ID.upper(), OPEN_ID, None),
    (OPEN_ID.replace("-", ""), OPEN_ID, None),
    ("91fa0c77", None, "91fa0c77"),
    ("«91fa0c77-d6cb»", None, "91fa0c77-d6cb"),
])
def test_a_failing_model_with_a_reference_falls_back_to_the_incident_tool(
        reference: str, incident_id: str | None, id_prefix: str | None) -> None:
    decision = router.decide(f"¿Está resuelta la incidencia {reference}?", failing_model)
    assert decision["sources"] == ["incidents"]
    assert (decision["incident_query"]["incident_id"], decision["incident_query"]["id_prefix"]) == (incident_id, id_prefix)
    assert (decision["router_fallback"], decision["fallback_reason"], decision["fallback_rule"]) == (
        True, "model_error: ConnectionError", "incident_reference")


@pytest.mark.parametrize("raw", ["no es JSON", '{"sources": "incidents"}', '{"sources": ["crm"]}'])
def test_an_unusable_answer_with_a_reference_falls_back_to_the_incident_tool(raw: str) -> None:
    decision = decide(raw)
    assert (decision["sources"], decision["fallback_rule"]) == (["incidents"], "incident_reference")


def test_a_slow_model_falls_back_after_its_limit_with_the_same_rule() -> None:
    release = threading.Event()
    started = time.perf_counter()
    slow = lambda question: release.wait(30) and "{}"  # noqa: E731
    with_reference = router.decide(QUESTION_WITH_ID, slow, timeout=0.2)
    without = router.decide(WITHOUT_REFERENCE, slow, timeout=0.2)
    release.set()
    assert time.perf_counter() - started < 1
    assert (with_reference["sources"], with_reference["fallback_reason"], with_reference["fallback_rule"]) == (
        ["incidents"], "timeout", "incident_reference")
    assert (without["sources"], without["fallback_reason"], without["fallback_rule"]) == (["knowledge"], "timeout", "knowledge")


@pytest.mark.parametrize("question", ["¿Y el ticket 482?", "¿Y la 91fa0c7?", "¿Y el pedido x91fa0c77z?", "¿Y la " + "a1" * 20 + "?"])
def test_something_that_is_not_a_reference_does_not_trigger_the_incident_rule(question: str) -> None:
    assert router.decide(question, failing_model)["fallback_rule"] == "knowledge"


def test_when_the_model_answers_its_decision_wins_over_a_reference_in_the_question() -> None:
    decision = decide({"sources": ["knowledge"]})  # la pregunta lleva un UUID completo
    assert decision["sources"] == ["knowledge"]
    assert (decision["router_fallback"], decision["fallback_reason"], decision["fallback_rule"]) == (False, None, None)


def test_a_failing_model_still_gives_the_real_status_of_the_incident() -> None:
    rag = TinyRag()
    graph = compile_graph(build_graph(lambda: rag, route_model=failing_model, incidents=FakeIncidents()))
    state = graph.invoke({"run_id": "r", "question": "¿Está resuelta la incidencia 91fa0c77?"})
    assert state["outcome"] == "answered" and f"La incidencia {OPEN_ID}" in state["answer"] and "«open»" in state["answer"]
    assert rag.calls == []


def test_the_router_limit_is_explicit_and_numeric() -> None:
    assert router.ROUTER_TIMEOUT_SECONDS == 5 and router.ROUTER_TEMPERATURE == 0


def test_the_router_prompt_stays_short() -> None:
    """Un prompt de 1 259 tokens (unos 4 700 caracteres) dobló la latencia y agotaba los 5 s en parte de las preguntas."""
    assert len(router.SYSTEM_PROMPT) < 3600


def test_a_code_block_around_the_json_is_accepted() -> None:
    assert decide("```json\n" + json.dumps(incidents_payload(incident_id=OPEN_ID)) + "\n```")["sources"] == ["incidents"]


def test_one_tool_per_run_and_the_tool_always_before_knowledge() -> None:
    decision = decide({"sources": ["knowledge", "inventory", "incidents", "knowledge"],
                       "inventory": {"product": "hub"}, "incidents": {"incident_id": OPEN_ID}})
    assert decision["sources"] == ["inventory", "knowledge"]
    assert decision["discarded"] == ["segunda tool en la misma corrida: incidents"]
    assert decision["incident_query"] is None and decision["inventory_query"]["product"] == "hub"


def test_the_knowledge_part_is_kept_only_in_a_mixed_question() -> None:
    mixed = decide({"sources": ["incidents", "knowledge"], "incidents": {"incident_id": OPEN_ID},
                    "knowledge_question": "  ¿Qué   garantía tenéis? "})
    assert (mixed["sources"], mixed["knowledge_question"]) == (["incidents", "knowledge"], "¿Qué garantía tenéis?")
    only_knowledge = decide({"sources": ["knowledge"], "knowledge_question": "otra pregunta"})
    assert only_knowledge["knowledge_question"] is None  # el RAG recibe la pregunta original (Parte 1)


def test_a_product_id_that_is_not_in_the_question_is_discarded() -> None:
    decision = decide({"sources": ["inventory"], "inventory": {"product_id": 7, "product": "hub"}}, "¿Hay hubs?")
    assert decision["inventory_query"] == {"product_id": None, "product": "hub", "limit": LOOKUP_LIMIT_DEFAULT}
    kept = decide({"sources": ["inventory"], "inventory": {"product_id": 4}}, "¿Stock del producto 4?")
    assert kept["inventory_query"]["product_id"] == 4


def test_an_inventory_question_without_a_product_has_no_reference() -> None:
    assert decide({"sources": ["inventory"], "inventory": {}}, "¿Tenemos stock?")["inventory_query"] is None


# --- El grafo con las tools: rutas, fallback y unión ------------------------------------------


class TinyRag:
    def __init__(self, chunks: int = 1) -> None:
        self.chunks, self.calls = chunks, []

    def retrieve(self, query: str) -> list[dict]:
        self.calls.append(("retrieve", query))
        return [{"source_document": "pricing-model", "section": "Modelo de Tarifas › Headhunting", "chunk_index": 0,
                 "score": 0.7, "text": "Texto ficticio."}][: self.chunks]

    def generate_answer(self, question: str, context: list[dict]) -> str:
        self.calls.append(("generate_answer", question))
        return RAG_ANSWER


def graph_run(payload: object, question: str, *, rag: TinyRag | None = None, incidents: object = None,
              inventory: object = None, **options: object) -> tuple[dict, TinyRag]:
    rag = rag or TinyRag()
    graph = compile_graph(build_graph(lambda: rag, route_model=model_returning(payload), incidents=incidents,
                                      inventory=inventory, **options))
    return graph.invoke({"run_id": "run-test", "question": question}), rag


def test_an_incident_question_is_answered_by_the_tool_without_the_rag() -> None:
    state, rag = graph_run(incidents_payload(incident_id=OPEN_ID), QUESTION_WITH_ID, incidents=FakeIncidents())
    assert rag.calls == []
    assert state["outcome"] == "answered" and "estado «open»" in state["answer"]
    assert state["answer"] == state["tool_answer"]


def test_an_inventory_question_is_answered_by_its_tool() -> None:
    state, rag = graph_run({"sources": ["inventory"], "inventory": {"product": "hub usb-c"}}, "¿Tenemos stock de hubs USB-C?",
                           inventory=FakeInventory())
    assert rag.calls == [] and "hay 7 unidades en stock" in state["answer"]


def test_a_knowledge_question_goes_to_the_rag_with_the_original_question() -> None:
    state, rag = graph_run({"sources": ["knowledge"]}, "¿Qué garantía tenéis?", incidents=FakeIncidents())
    assert rag.calls == [("retrieve", "¿Qué garantía tenéis?"), ("generate_answer", "¿Qué garantía tenéis?")]
    assert state["answer"] == RAG_ANSWER and state.get("tool_answer") is None


def test_a_mixed_question_uses_the_tool_first_and_the_rag_with_the_knowledge_part() -> None:
    reader = FakeIncidents()
    state, rag = graph_run({"sources": ["incidents", "knowledge"], "incidents": {"id_prefix": "91fa0c77"},
                            "knowledge_question": "¿Qué garantía tenéis?"},
                           "¿En qué estado está la incidencia 91fa0c77 y qué garantía tenéis?", incidents=reader)
    assert reader.calls and rag.calls == [("retrieve", "¿Qué garantía tenéis?"), ("generate_answer", "¿Qué garantía tenéis?")]
    answer = state["answer"]
    assert answer.index("estado «open»") < answer.index("garantía de reemplazo")
    assert answer.endswith("Fuentes:\n- gestor de incidencias\n- pricing-model › Modelo de Tarifas › Headhunting")
    assert state["outcome"] == "answered"
    # El LLM del RAG no recibe nada de la incidencia: solo la parte de conocimiento.
    assert all(OPEN_ID[:8] not in str(call) for call in rag.calls)


def test_a_slow_incident_manager_goes_to_the_fallback_in_about_3_seconds_without_hanging() -> None:
    release = threading.Event()

    class HangingIncidents(FakeIncidents):
        def get(self, incident_id: UUID) -> dict | None:
            release.wait(30)
            return None

    started = time.perf_counter()
    state, rag = graph_run(incidents_payload(incident_id=OPEN_ID), QUESTION_WITH_ID, incidents=HangingIncidents())
    elapsed = time.perf_counter() - started
    release.set()
    assert TOOL_TIMEOUT_SECONDS <= elapsed < TOOL_TIMEOUT_SECONDS + 1
    assert (state["outcome"], state["tool_result"]["cause"]) == ("tool_fallback", "timeout")
    assert state["answer"].startswith("No he podido confirmar el estado de esa incidencia ahora mismo")
    assert not any(status in state["answer"] for status in STATUSES) and rag.calls == []


def test_an_unknown_id_answers_not_found_without_a_status() -> None:
    missing = str(uuid4())
    state, _ = graph_run(incidents_payload(incident_id=missing), f"¿Y la incidencia {missing}?", incidents=FakeIncidents())
    assert state["answer"].startswith("No encuentro ninguna incidencia con ese identificador")
    assert not any(status in state["answer"] for status in STATUSES)


def test_the_ticket_482_of_the_brief_gets_an_honest_answer_and_no_lookup() -> None:
    reader = FakeIncidents()
    state, _ = graph_run(incidents_payload(incident_id="482"), "¿En qué estado está el ticket 482?", incidents=reader)
    assert reader.calls == [] and state["tool_result"]["cause"] == "no_reference"
    assert "UUID" in state["answer"] and not any(status in state["answer"] for status in STATUSES)


def test_a_mixed_question_with_a_failing_tool_still_answers_the_knowledge_part() -> None:
    state, rag = graph_run({"sources": ["incidents", "knowledge"], "incidents": {"incident_id": OPEN_ID},
                            "knowledge_question": "¿Qué garantía tenéis?"},
                           f"¿Cómo está la {OPEN_ID} y qué garantía tenéis?",
                           incidents=FakeIncidents(error=ConnectionError("caído")))
    assert state["outcome"] == "tool_fallback" and len(rag.calls) == 2
    assert state["answer"].startswith("No he podido confirmar el estado de esa incidencia")
    assert "garantía de reemplazo" in state["answer"]


def test_a_failed_router_keeps_the_behaviour_of_part_1() -> None:
    state, rag = graph_run("esto no es JSON", "¿Cuánto cuesta?", incidents=FakeIncidents())
    assert state["route"]["fallback_reason"] == "invalid_json"
    assert [call[0] for call in rag.calls] == ["retrieve", "generate_answer"] and state["answer"] == RAG_ANSWER


def test_an_invalid_question_never_reaches_the_router() -> None:
    def must_not_be_called(question: str) -> str:
        raise AssertionError("el enrutador no debe llamarse con una pregunta vacía")

    state = compile_graph(build_graph(lambda: TinyRag(), route_model=must_not_be_called)).invoke(
        {"run_id": "r", "question": "   "})
    assert state["outcome"] == "invalid_question" and "route" not in state


# --- El trace (versión 3): fuentes en orden, decisión del enrutador y resumen de cada tool ------

SETTINGS = {"generation_model": "modelo-ficticio", "min_score": 0.25, "top_k": 5}


def traced_run(tmp_path, payload: object, question: str, **readers: object) -> dict:
    runner = build_runner(tmp_path, load_rag=lambda: TinyRag(), route_model=model_returning(payload),
                          settings=lambda: SETTINGS, **readers)
    result = runner.run(question)
    return json.loads((tmp_path / f"{result.run_id}.json").read_text(encoding="utf-8"))


def _node(trace: dict, name: str) -> dict:
    return next(node for node in trace["nodes"] if node["node"] == name)


def test_the_trace_of_an_incident_run_names_the_tool_its_input_and_ids_and_statuses(tmp_path) -> None:
    trace = traced_run(tmp_path, incidents_payload(incident_id=OPEN_ID), QUESTION_WITH_ID, incidents=FakeIncidents())
    assert trace["trace_version"] == TRACE_VERSION == 3
    assert trace["sources_used"] == ["incidents"]
    assert trace["path"] == ["receive_question", "route_question", "lookup_incidents", "compose_tool_answer"]
    assert trace["route"]["sources"] == ["incidents"] and trace["route"]["incident_query"]["incident_id"] == OPEN_ID
    tool = _node(trace, "lookup_incidents")["result"]["tool"]
    assert tool["input"]["incident_id"] == OPEN_ID and (tool["cause"], tool["error_class"]) == (None, None)
    assert tool["output"] == {"found": True, "total": 1, "incidents": [{"id": OPEN_ID, "status": "open"}]}
    assert _node(trace, "lookup_incidents")["duration_ms"] >= 0
    assert "Incidencia ficticia abierta" not in json.dumps(tool, ensure_ascii=False)  # ni título ni descripción


def test_the_trace_says_router_fallback_and_the_rule_it_applied(tmp_path) -> None:
    trace = traced_run(tmp_path, "esto no es JSON", QUESTION_WITH_ID, incidents=FakeIncidents())
    route = trace["route"]
    assert (route["router_fallback"], route["fallback_reason"], route["fallback_rule"]) == (True, "invalid_json", "incident_reference")
    assert trace["sources_used"] == ["incidents"] and trace["outcome"] == "answered"


def test_the_trace_of_an_unsupported_filter_names_its_cause(tmp_path) -> None:
    trace = traced_run(tmp_path, incidents_payload(branch="Madrid"), MADRID, incidents=FakeIncidents())
    tool = _node(trace, "lookup_incidents")["result"]["tool"]
    assert (tool["cause"], tool["input"], tool["output"]) == ("unsupported_filter", None, None)
    assert trace["route"]["unsupported_filters"] == [{"filter": "branch", "value": "Madrid"}]


def test_the_trace_of_a_mixed_run_keeps_the_order_of_the_sources(tmp_path) -> None:
    trace = traced_run(tmp_path, {"sources": ["incidents", "knowledge"], "incidents": {"incident_id": OPEN_ID},
                                  "knowledge_question": "¿Qué garantía tenéis?"},
                       f"¿Cómo está la {OPEN_ID} y qué garantía tenéis?", incidents=FakeIncidents())
    assert trace["sources_used"] == ["incidents", "knowledge"]
    assert trace["path"] == ["receive_question", "route_question", "lookup_incidents", "compose_tool_answer",
                             "retrieve", "generate", "combine_answers"]
    assert trace["route"]["knowledge_question"] == "¿Qué garantía tenéis?"


def test_the_trace_of_a_fallback_keeps_the_cause_and_the_error_class(tmp_path) -> None:
    trace = traced_run(tmp_path, incidents_payload(incident_id=OPEN_ID), QUESTION_WITH_ID,
                       incidents=FakeIncidents(error=ConnectionError("caído")))
    assert trace["outcome"] == "tool_fallback" and trace["sources_used"] == ["incidents"]
    assert trace["path"][-1] == "tool_fallback"
    tool = _node(trace, "lookup_incidents")["result"]["tool"]
    assert (tool["cause"], tool["error_class"], tool["output"]) == ("unavailable", "ConnectionError", None)
    assert "caído" not in json.dumps(trace, ensure_ascii=False)  # la clase, nunca el mensaje


def test_the_trace_of_an_inventory_run_keeps_id_sku_and_stock(tmp_path) -> None:
    trace = traced_run(tmp_path, {"sources": ["inventory"], "inventory": {"product": "hub usb-c"}},
                       "¿Tenemos stock de hubs USB-C?", inventory=FakeInventory())
    assert trace["sources_used"] == ["inventory"]
    assert _node(trace, "lookup_inventory")["result"]["tool"]["output"] == {
        "found": True, "total": 1, "products": [{"id": 4, "sku": "TEST-PER-002", "current_stock": 7}]}


def test_the_trace_of_a_failed_router_says_so_and_uses_the_knowledge_route(tmp_path) -> None:
    trace = traced_run(tmp_path, "esto no es JSON", "¿Cuánto cuesta?")
    assert trace["sources_used"] == ["knowledge"]
    assert (trace["route"]["router_fallback"], trace["route"]["fallback_reason"]) == (True, "invalid_json")
    assert "esto no es JSON" not in json.dumps(trace, ensure_ascii=False)  # la decisión validada, no el texto


def test_the_cli_list_shows_the_sources_in_order(tmp_path, capsys) -> None:
    trace = traced_run(tmp_path, {"sources": ["incidents", "knowledge"], "incidents": {"incident_id": OPEN_ID},
                                  "knowledge_question": "¿Qué garantía tenéis?"},
                       f"¿Cómo está la {OPEN_ID} y qué garantía tenéis?", incidents=FakeIncidents())
    assert cli.main(["--traces-dir", str(tmp_path), "list"]) == 0
    line = capsys.readouterr().out
    assert trace["run_id"] in line and "incidents,knowledge" in line
