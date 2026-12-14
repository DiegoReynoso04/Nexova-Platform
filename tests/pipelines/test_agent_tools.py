"""Tests unitarios de las tools del agente (Hito 8, Parte 2), sin red ni servicios: los lectores son dobles.

Corre con el venv de `services/api`, el único con `langgraph`:

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_agent_tools.py

Cubre el timeout de cada llamada (`call_with_timeout`, `TOOL_TIMEOUT_SECONDS = 3`), los contratos
de entrada y salida, las dos tools (`lookup_incidents`, `lookup_inventory`), sus nodos (salida tipada,
causas del fallback y timeout), las respuestas sin LLM (`compose_tool_answer`, `tool_fallback`) y la
unión con el RAG (`combine_answers`). Los adaptadores sobre los servicios reales se prueban en
`services/api/tests/test_agent_readers.py`.
"""

import threading
import time
from uuid import UUID, uuid4

import pytest
from nexova_shared.incidents import IncidentStatus

from agent import answers, nodes, tools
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


def test_filters_without_matches_say_so() -> None:
    update = nodes.make_lookup_incidents(FakeIncidents())(state_with(incident_query=incident_query(status="discarded")))
    assert _compose(update) == ("No hay ninguna incidencia con estado «discarded» en el gestor de incidencias ahora "
                                "mismo.\n\nFuentes: gestor de incidencias")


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
