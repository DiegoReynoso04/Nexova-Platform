"""Tests unitarios de las tools del agente (Hito 8, Parte 2), sin red ni servicios: los lectores son dobles.

Corre con el venv de `services/api`, el único con `langgraph`:

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_agent_tools.py

Cubre el timeout de cada llamada (`call_with_timeout`, `TOOL_TIMEOUT_SECONDS = 3`) y los contratos
de entrada y salida. Los adaptadores sobre los servicios reales se prueban en
`services/api/tests/test_agent_readers.py`.
"""

import threading
import time

import pytest

from agent import tools
from agent.tools import TOOL_TIMEOUT_SECONDS, ToolTimeoutError, call_with_timeout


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
