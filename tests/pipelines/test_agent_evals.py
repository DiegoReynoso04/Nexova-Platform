"""Evals del agente LangGraph (Hito 8, Parte 1) contra traces reales grabados, no en vivo.

Los traces de `data/eval/agent/traces/` se grabaron una vez con Qdrant y el gateway reales
(`scripts/record_agent_traces.py`; preguntas en `data/eval/agent/questions.json`). Estos tests solo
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
Además: cada fixture es el de su caso, con el modelo y el umbral de producción, y ninguno lleva
secretos, URLs ni el texto de los chunks.
"""

import json
import re
from pathlib import Path

import pytest

from agent.state import NO_INFORMATION_ANSWER
from agent.tracing import TRACE_VERSION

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


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_no_fixture_carries_secrets_urls_or_chunk_text(case_id: str) -> None:
    text = (EVAL_DIR / "traces" / f"{case_id}.json").read_text(encoding="utf-8")
    assert LEAKS.search(text) is None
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
