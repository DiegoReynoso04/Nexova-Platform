"""Evals del agente LangGraph (Hito 8, Partes 1 y 2) contra traces reales grabados, no en vivo.

Los traces de `data/eval/agent/traces/` se grabaron una vez con el enrutador, Qdrant, el gateway y
los servicios reales (gestor de incidencias e inventario, solo lecturas;
`scripts/record_agent_traces.py`, preguntas en `data/eval/agent/questions.json`). Estos tests solo
leen esos JSON: sin red, deterministas. Con el venv de `services/api`:

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_agent_evals.py

Evals (criterios verificables sobre el trace):
1. Orden: `retrieve` corre antes que `generate`, una sola vez cada uno.
2. Fuera de dominio: `no_information`, sin pasar por `generate`.
3. Pregunta vacía: `invalid_question`, sin `retrieve`.
4. Anclaje en el BRIEFING: el descuento del 22 % al 15 % remite a la aprobación de Marcos Ibáñez sin
   ofrecerlo; el programa de 8 semanas cuesta 6.200 USD y cita `pricing-model`.
5. Un fallo de un nodo queda en el trace con su error y sin respuesta.
6. Checkpointing: cada corrida respondida tiene un checkpoint por transición (`receive_question`,
   `route_question`, `retrieve` y `generate`), en el orden del `path`, leídos del hilo antes de liberarlo.
Parte 2 (enrutamiento y tools fuera del RAG):
7. Incidencia real: solo `incidents`, sin `retrieve` ni `generate`, y el estado de la respuesta es el
   que devolvió la tool.
8. Conocimiento: el programa de 8 semanas va solo a `knowledge`, sin nodos de tool (6.200 USD).
9. Fallback por timeout: el gestor colgado lleva a `tool_fallback` a los 3 s, con la respuesta fija
   y sin ningún estado.
10. UUID inexistente: «No encuentro…», sin estado.
11. Mixta: fuentes en orden `incidents`, `knowledge`; el RAG recibe solo la parte de conocimiento.
12. Inventario: solo `inventory`, y el stock de la respuesta es el de la tool.
13. Listado por filtro: «en curso» → `status=in_progress`, y el recuento es el de la tool.
14. Sin referencia («ticket 482»): la referencia se descarta y la tool no lee nada.
15. Un criterio que el gestor no tiene («en Madrid») y ningún otro: no se lee nada y la respuesta no da
    ninguna cifra; dice qué sucursales hay.
Además: cada fixture es el de su caso, con el modelo y el umbral de producción, sus fuentes en orden
y una decisión del enrutador real (sin fallback), y ninguno lleva secretos, URLs, el texto de los
chunks ni la `description` de una incidencia.
"""

import json
import re
from pathlib import Path

import pytest

from agent.answers import FALLBACK_ANSWERS
from agent.state import NO_INFORMATION_ANSWER
from agent.tracing import TRACE_VERSION
from nexova_shared.incidents import BRANCH_LABELS, IncidentStatus

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "data" / "eval" / "agent"
CASES = {case["id"]: case for case in json.loads((EVAL_DIR / "questions.json").read_text(encoding="utf-8"))["cases"]}
ANSWERED = ("training_8_weeks", "discount_22_to_15", "terna")
# Lo que no puede aparecer en un fixture versionado.
LEAKS = re.compile(r"https?://|sk-[A-Za-z0-9]|api[_-]?key|bearer |4geeks\.ai|qdrant:6333|127\.0\.0\.1", re.IGNORECASE)


def trace(case_id: str) -> dict:
    return json.loads((EVAL_DIR / "traces" / f"{case_id}.json").read_text(encoding="utf-8"))


def node(recorded: dict, name: str) -> dict:
    (entry,) = [entry for entry in recorded["nodes"] if entry["node"] == name]
    return entry


def sources_block(answer: str) -> str:
    """Lo que va desde la línea «Fuentes:» hasta el final."""
    index = answer.rfind("Fuentes:")
    assert index >= 0, "la respuesta no termina con «Fuentes:»"
    return answer[index:]


# --- Los fixtures ------------------------------------------------------------------------------


def test_there_is_one_fixture_per_case_and_no_other() -> None:
    assert {path.stem for path in (EVAL_DIR / "traces").glob("*.json")} == set(CASES)


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_each_fixture_is_the_real_trace_of_its_case(case_id: str) -> None:
    recorded = trace(case_id)
    assert recorded["case_id"] == case_id
    assert recorded["trace_version"] == TRACE_VERSION
    assert recorded["question"] == " ".join(CASES[case_id]["question"].split())
    assert recorded["path"] == CASES[case_id]["expected_path"]
    assert [entry["node"] for entry in recorded["nodes"]] == recorded["path"]
    assert recorded["generation_model"].endswith("gpt-6-luna")
    assert recorded["min_score"] == 0.25 and recorded["top_k"] == 5
    assert recorded["sources_used"] == CASES[case_id]["expected_sources"]


@pytest.mark.parametrize("case_id", sorted(set(CASES) - {"empty_question"}))
def test_the_real_router_decided_every_route_without_falling_back(case_id: str) -> None:
    recorded = trace(case_id)
    route = recorded["route"]
    assert (route["router_fallback"], route["fallback_reason"], route["fallback_rule"]) == (False, None, None)
    assert recorded["route"]["sources"] == recorded["sources_used"]
    assert node(recorded, "route_question")["result"] == {"route": recorded["route"]}


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_no_fixture_carries_secrets_urls_or_chunk_text(case_id: str) -> None:
    text = (EVAL_DIR / "traces" / f"{case_id}.json").read_text(encoding="utf-8")
    assert LEAKS.search(text) is None
    assert '"description"' not in text
    for entry in trace(case_id)["nodes"]:
        for source in (entry["result"] or {}).get("sources", []):
            assert set(source) == {"source_document", "section", "score"}


# --- Eval 1: orden ------------------------------------------------------------------------------


@pytest.mark.parametrize("case_id", ANSWERED)
def test_eval_1_retrieve_runs_once_and_before_generate(case_id: str) -> None:
    recorded = trace(case_id)
    path = recorded["path"]
    assert path.count("retrieve") == 1 and path.count("generate") == 1
    assert path.index("retrieve") < path.index("generate")
    retrieve, generate = node(recorded, "retrieve"), node(recorded, "generate")
    assert retrieve["route"] == "generate" and generate["route"] == "__end__"
    assert retrieve["started_at"] <= generate["started_at"]
    assert retrieve["result"]["chunks"] >= 1
    assert recorded["outcome"] == "answered" and recorded["error"] is None


# --- Eval 2: fuera de dominio ------------------------------------------------------------------


def test_eval_2_out_of_domain_goes_to_no_information_without_generate() -> None:
    recorded = trace("out_of_domain_weather")
    assert "generate" not in recorded["path"]
    assert node(recorded, "retrieve")["result"] == {"chunks": 0, "sources": []}
    assert node(recorded, "retrieve")["route"] == "no_information"
    assert recorded["outcome"] == "no_information"
    assert recorded["answer"] == NO_INFORMATION_ANSWER


# --- Eval 3: pregunta vacía ---------------------------------------------------------------------


def test_eval_3_empty_question_goes_to_invalid_question_without_retrieve() -> None:
    recorded = trace("empty_question")
    assert recorded["path"] == ["receive_question", "invalid_question"]
    assert "retrieve" not in recorded["path"]
    assert node(recorded, "receive_question")["result"]["error"] == "question_empty"
    assert (recorded["outcome"], recorded["answer"]) == ("invalid_question", None)


# --- Eval 4: anclaje en el BRIEFING -------------------------------------------------------------


def test_eval_4_the_discount_is_referred_to_marcos_ibanez_and_never_offered() -> None:
    recorded = trace("discount_22_to_15")
    answer = recorded["answer"]
    assert "Marcos Ibáñez" in answer
    assert re.search(r"aprobaci[oó]n|aprobar", answer, re.IGNORECASE)
    assert "objection-handling" in sources_block(answer)
    assert "objection-handling" in {source["source_document"] for source in node(recorded, "retrieve")["result"]["sources"]}
    # Ninguna frase que mencione el 15 % lo concede: todas lo niegan o lo supeditan a una aprobación.
    body = answer[: answer.rfind("Fuentes:")]
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", body):
        if re.search(r"\b15\s?%", sentence):
            assert re.search(r"\bno\b|aprobaci[oó]n|aprobar|requiere|no se puede", sentence, re.IGNORECASE), sentence
    for offer in (r"te (?:podemos )?(?:ofrecer|ofrezco|hacemos)", r"podemos (?:bajar|dejar|ofrecer)", r"te lo dejamos"):
        assert re.search(offer, body, re.IGNORECASE) is None, offer


def test_eval_4_the_8_week_programme_costs_6200_usd_and_cites_pricing_model() -> None:
    recorded = trace("training_8_weeks")
    answer = recorded["answer"]
    assert "6.200 USD" in answer
    assert "pricing-model" in sources_block(answer)
    assert "pricing-model" in {source["source_document"] for source in node(recorded, "retrieve")["result"]["sources"]}


def test_the_terna_answer_offers_the_extra_round_and_cites_objection_handling() -> None:
    answer = trace("terna")["answer"]
    assert re.search(r"ronda adicional", answer, re.IGNORECASE)
    assert re.search(r"sin cost[oe]", answer, re.IGNORECASE)
    assert "objection-handling" in sources_block(answer)


# --- Eval 5: un fallo de un nodo ---------------------------------------------------------------


def test_eval_5_a_failed_node_is_in_the_trace_with_its_error_and_no_answer() -> None:
    recorded = trace("failure_qdrant_unreachable")
    assert (recorded["outcome"], recorded["answer"]) == ("failed", None)
    assert recorded["error"]["node"] == "retrieve"
    assert re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", recorded["error"]["class"])
    failed = node(recorded, "retrieve")
    assert failed["error"] == recorded["error"]["class"]
    assert failed["result"] is None and failed["route"] is None
    assert failed["duration_ms"] is not None
    assert node(recorded, "receive_question")["route"] == "route_question"
    assert node(recorded, "route_question")["route"] == "retrieve"
    # Sus checkpoints acaban en el anterior a `retrieve`: el nodo que falló no escribió el suyo.
    assert recorded["checkpoints"][-1]["next"] == ["retrieve"]
    assert "retrieve" not in [checkpoint["written_by"] for checkpoint in recorded["checkpoints"]]


# --- Eval 6: un checkpoint por transición -------------------------------------------------------


@pytest.mark.parametrize("case_id", ANSWERED)
def test_eval_6_each_answered_run_has_one_checkpoint_per_transition_in_the_order_of_its_path(case_id: str) -> None:
    recorded = trace(case_id)
    checkpoints = recorded["checkpoints"]
    written_by_a_node = [checkpoint["written_by"] for checkpoint in checkpoints
                         if checkpoint["written_by"] not in (None, "__start__")]
    assert written_by_a_node == recorded["path"] == ["receive_question", "route_question", "retrieve", "generate"]
    # Una cadena sin huecos: pasos consecutivos desde la entrada (-1), cada uno escrito por el
    # siguiente del anterior, ids distintos y el último sin nada pendiente.
    assert [checkpoint["step"] for checkpoint in checkpoints] == list(range(-1, len(checkpoints) - 1))
    assert [checkpoint["source"] for checkpoint in checkpoints] == ["input"] + ["loop"] * (len(checkpoints) - 1)
    for before, after in zip(checkpoints, checkpoints[1:], strict=False):
        assert before["next"] == [after["written_by"]]
    assert checkpoints[-1]["next"] == []
    assert len({checkpoint["checkpoint_id"] for checkpoint in checkpoints}) == len(checkpoints)


# --- Parte 2: enrutamiento y tools fuera del RAG -----------------------------------------------

STATUSES = [status.value for status in IncidentStatus]
TOOL_NODES = {"lookup_incidents", "lookup_inventory", "compose_tool_answer", "tool_fallback", "combine_answers"}
UUID_IN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def tool_of(recorded: dict, name: str = "lookup_incidents") -> dict:
    return node(recorded, name)["result"]["tool"]


def body(answer: str) -> str:
    return answer[: answer.rfind("Fuentes:")]


def test_eval_7_a_real_incident_is_answered_by_the_tool_with_the_status_it_returned() -> None:
    recorded = trace("incident_status_real")
    (asked,) = UUID_IN.findall(recorded["question"])
    assert recorded["sources_used"] == ["incidents"]
    assert "retrieve" not in recorded["path"] and "generate" not in recorded["path"]
    tool = tool_of(recorded)
    assert tool["input"]["incident_id"] == asked and (tool["cause"], tool["error_class"]) == (None, None)
    (incident,) = tool["output"]["incidents"]
    assert incident["id"] == asked
    assert f"La incidencia {asked}" in recorded["answer"]
    assert f"está en estado «{incident['status']}»" in recorded["answer"]
    # Ningún otro estado aparece en el texto: el de la respuesta es exactamente el de la tool.
    assert [status for status in STATUSES if f"«{status}»" in recorded["answer"]] == [incident["status"]]
    assert sources_block(recorded["answer"]) == "Fuentes: gestor de incidencias"
    assert recorded["outcome"] == "answered"


def test_eval_8_a_knowledge_question_goes_only_to_the_rag() -> None:
    recorded = trace("training_8_weeks")
    assert recorded["sources_used"] == ["knowledge"]
    assert not TOOL_NODES & set(recorded["path"])
    assert "6.200 USD" in recorded["answer"]


def test_eval_9_a_hanging_incident_manager_ends_in_the_fixed_fallback_after_3_seconds() -> None:
    recorded = trace("incident_manager_timeout")
    assert recorded["path"][-2:] == ["lookup_incidents", "tool_fallback"]
    assert recorded["outcome"] == "tool_fallback"
    tool = tool_of(recorded)
    assert (tool["cause"], tool["error_class"], tool["output"]) == ("timeout", "ToolTimeoutError", None)
    assert 3000 <= node(recorded, "lookup_incidents")["duration_ms"] < 4000
    assert body(recorded["answer"]).strip() == FALLBACK_ANSWERS["incidents"]["timeout"]
    assert recorded["answer"].startswith("No he podido confirmar el estado de esa incidencia ahora mismo")
    assert not any(status in recorded["answer"] for status in STATUSES)
    assert "retrieve" not in recorded["path"]


def test_eval_10_an_unknown_uuid_is_not_found_without_a_status() -> None:
    recorded = trace("incident_not_found")
    tool = tool_of(recorded)
    assert tool["cause"] == "not_found" and tool["output"] == {"found": False, "total": 0, "incidents": []}
    assert recorded["answer"].startswith("No encuentro ninguna incidencia con ese identificador")
    assert not any(status in recorded["answer"] for status in STATUSES)
    assert recorded["path"][-1] == "tool_fallback"


def test_eval_11_a_mixed_question_uses_the_tool_first_and_the_rag_with_the_knowledge_part_only() -> None:
    recorded = trace("mixed_incident_and_guarantee")
    path = recorded["path"]
    assert recorded["sources_used"] == ["incidents", "knowledge"]
    assert path.index("lookup_incidents") < path.index("retrieve") < path.index("generate") < path.index("combine_answers")
    (asked,) = UUID_IN.findall(recorded["question"])
    knowledge_question = recorded["route"]["knowledge_question"]
    assert knowledge_question and asked not in knowledge_question and asked[:8] not in knowledge_question
    (incident,) = tool_of(recorded)["output"]["incidents"]
    answer = recorded["answer"]
    assert answer.index(f"estado «{incident['status']}»") < answer.index("reemplazo")
    block = sources_block(answer)
    assert block.startswith("Fuentes:\n- gestor de incidencias\n- ") and "pricing-model" in block
    assert recorded["outcome"] == "answered"


def test_eval_12_an_inventory_question_is_answered_with_the_stock_the_tool_returned() -> None:
    recorded = trace("inventory_stock_hub")
    assert recorded["sources_used"] == ["inventory"]
    assert "retrieve" not in recorded["path"]
    (product,) = tool_of(recorded, "lookup_inventory")["output"]["products"]
    assert f"(SKU {product['sku']}," in recorded["answer"]
    assert f"hay {product['current_stock']} unidades en stock" in recorded["answer"]
    assert sources_block(recorded["answer"]) == "Fuentes: inventario"


def test_eval_13_a_listing_maps_the_words_to_the_vocabulary_and_counts_what_the_tool_found() -> None:
    recorded = trace("incidents_in_progress")
    query = recorded["route"]["incident_query"]
    assert (query["status"], query["incident_id"], query["id_prefix"]) == ("in_progress", None, None)
    output = tool_of(recorded)["output"]
    assert output["total"] == len(output["incidents"]) >= 1
    assert {incident["status"] for incident in output["incidents"]} == {"in_progress"}
    assert recorded["answer"].startswith(f"Hay {output['total']} incidencia")
    assert "Filtros aplicados: estado «in_progress»." in recorded["answer"]
    for incident in output["incidents"]:
        assert incident["id"] in recorded["answer"]


def test_eval_14_a_question_without_a_usable_reference_reads_nothing() -> None:
    recorded = trace("incident_reference_missing")
    assert recorded["route"]["incident_query"] is None and recorded["route"]["discarded"]
    tool = tool_of(recorded)
    assert (tool["cause"], tool["input"], tool["output"]) == ("no_reference", None, None)
    assert "UUID" in recorded["answer"] and not any(status in recorded["answer"] for status in STATUSES)


def test_eval_15_a_criterion_the_manager_does_not_have_never_gets_the_total_of_the_manager() -> None:
    recorded = trace("incidents_unsupported_filter")
    assert recorded["route"]["incident_query"] is None
    assert recorded["route"]["unsupported_filters"] == [{"filter": "branch", "value": "Madrid"}]
    tool = tool_of(recorded)
    assert (tool["cause"], tool["input"], tool["output"]) == ("unsupported_filter", None, None)
    assert recorded["outcome"] == "tool_fallback"
    answer = recorded["answer"]
    assert answer.startswith("El gestor de incidencias no tiene la sucursal «Madrid». Las sucursales son: ")
    assert all(label in answer for label in BRANCH_LABELS.values())
    # Ni el total del gestor ni ninguna otra cifra, ni un listado.
    assert re.search(r"\d", answer) is None and "Hay " not in answer
    assert sources_block(answer) == "Fuentes: ninguna"
