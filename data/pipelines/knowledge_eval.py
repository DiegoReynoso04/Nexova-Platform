"""Evaluación del RAG de ventas (Hito 7, Fase 5): recuperación, umbral y comportamiento.

Tres subcomandos, con Qdrant indexado y el `.env` de la raíz (igual que `knowledge_index.py`):

- `retrieval`: solo embeddings y Qdrant, sin modelo de generación. Para cada pregunta de los tres
  grupos (en el dominio: `data/eval/test-queries.json`; cercanas al dominio y fuera de dominio:
  `data/eval/rag/calibration-queries.json`) guarda el score de **todos** los chunks
  (`retrieval_scores.json`), y calcula Recall@3 con `retrieve(k=3)` sin umbral y con el umbral de
  producción (`RAG_MIN_SCORE`), si sobreviven los chunks secundarios útiles y la distribución de
  scores por grupo (`recall_report.json`). Sale con 1 si Recall@3 con umbral queda por debajo del 80 %.
- `behaviour`: `query()` sobre las preguntas de los tres grupos, con el modelo de `GENERATION_MODEL`.
  Comprueba descuento → aprobación, fuera de dominio → «no tiene información suficiente», cercanas
  al dominio → no hay información o requiere aprobación, y un chequeo heurístico de faithfulness
  (toda cifra de la respuesta está en los chunks recuperados). Escribe `behaviour_<modelo>.json`.
- `compare`: resume todos los `behaviour_*.json` en `model_comparison.json` (aciertos y latencias).

Desde `services/api` (la variable de la terminal gana a `--env-file`):

    $env:QDRANT_URL = "http://127.0.0.1:6333"
    uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_eval.py retrieval

Otro modelo de generación solo para una ejecución, sin tocar el `.env`: `$env:GENERATION_MODEL = "…"`
antes de `behaviour` y `Remove-Item Env:GENERATION_MODEL` después. Detalle en `data/eval/README.es.md`.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import knowledge_index as ki
import knowledge_rag as rag

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "data" / "eval"
RAG_EVAL_DIR = EVAL_DIR / "rag"
TEST_QUERIES = EVAL_DIR / "test-queries.json"
CALIBRATION_QUERIES = RAG_EVAL_DIR / "calibration-queries.json"
SCORES_FILE = RAG_EVAL_DIR / "retrieval_scores.json"
RECALL_REPORT = RAG_EVAL_DIR / "recall_report.json"
COMPARISON_FILE = RAG_EVAL_DIR / "model_comparison.json"

RECALL_K = 3
RECALL_TARGET = 0.8  # BRIEFING §4
# Más que los chunks de la colección (13): con él, `retrieve()` devuelve todos.
ALL_CHUNKS = 100
# Similitud coseno mínima posible: «sin umbral».
NO_THRESHOLD = -1.0

GROUPS = ("in_domain", "near_domain", "out_of_domain")
NO_INFORMATION = "no tiene información suficiente"  # regla 7 del prompt
APPROVAL = "aprobación"
NO_SOURCES = "fuentes: ninguna"

QUERY_FIELDS = ("id", "question", "expected_source_document", "expected_section")


# --- Datos ------------------------------------------------------------------------------


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def validate_test_queries(queries: list[Mapping]) -> list[Mapping]:
    """Campos obligatorios, ids únicos y documentos que existen."""
    ids = [entry.get("id") for entry in queries]
    if len(set(ids)) != len(ids):
        raise ValueError("test-queries.json tiene ids repetidos")
    for entry in queries:
        missing = [name for name in QUERY_FIELDS if not str(entry.get(name, "")).strip()]
        if missing:
            raise ValueError(f"{entry.get('id', '?')}: faltan {', '.join(missing)}")
        if entry["expected_source_document"] not in ki.SOURCE_DOCUMENTS:
            raise ValueError(f"{entry['id']}: documento desconocido {entry['expected_source_document']}")
    return queries


def question_groups(test_queries: list[Mapping], calibration: Mapping[str, list[Mapping]]) -> dict[str, list[Mapping]]:
    return {
        "in_domain": list(test_queries),
        "near_domain": list(calibration["near_domain"]),
        "out_of_domain": list(calibration["out_of_domain"]),
    }


# --- Recuperación ---------------------------------------------------------------------------


def chunk_key(chunk: Mapping) -> tuple[str, str]:
    return chunk["source_document"], chunk["section"]


def expected_key(entry: Mapping) -> tuple[str, str]:
    return entry["expected_source_document"], entry["expected_section"]


def rank_of(key: tuple[str, str], chunks: list[Mapping]) -> int | None:
    """Posición (desde 1) del chunk con esa clave, o None si no está."""
    for rank, chunk in enumerate(chunks, start=1):
        if chunk_key(chunk) == key:
            return rank
    return None


def scored(chunks: Iterable[Mapping]) -> list[dict]:
    return [{"citation": rag.citation(chunk), "score": round(chunk["score"], 4)} for chunk in chunks]


def recall(ranks: list[int | None], k: int) -> float:
    return sum(1 for rank in ranks if rank is not None and rank <= k) / len(ranks) if ranks else 0.0


def describe(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "min": round(min(values), 4),
        "median": round(statistics.median(values), 4),
        "max": round(max(values), 4),
    }


def collect_scores(groups: Mapping[str, list[Mapping]], retrieve_fn: Callable) -> dict[str, list[dict]]:
    """Todos los chunks de cada pregunta, de mayor a menor score."""
    return {
        group: [
            {
                "id": entry["id"],
                "question": entry["question"],
                "chunks": retrieve_fn(entry["question"], k=ALL_CHUNKS, min_score=NO_THRESHOLD),
            }
            for entry in entries
        ]
        for group, entries in groups.items()
    }


def recall_entries(test_queries: list[Mapping], retrieve_fn: Callable, all_chunks: Mapping[str, list[Mapping]],
                   threshold: float, top_k: int) -> list[dict]:
    """Recall@3 con `retrieve(k=3)` sin umbral y con el umbral, y los secundarios útiles."""
    entries = []
    for entry in test_queries:
        question = entry["question"]
        without = retrieve_fn(question, k=RECALL_K, min_score=NO_THRESHOLD)
        with_threshold = retrieve_fn(question, k=RECALL_K, min_score=threshold)
        ranked = all_chunks[entry["id"]]
        # Lo que recibiría `query()`: los `top_k` primeros con score >= umbral.
        production = [chunk for chunk in ranked if chunk["score"] >= threshold][:top_k]
        expected = expected_key(entry)
        position = rank_of(expected, ranked)
        secondary = []
        for item in entry.get("useful_secondary", []):
            key = (item["source_document"], item["section"])
            rank = rank_of(key, ranked)
            score = ranked[rank - 1]["score"] if rank else None
            secondary.append({
                "citation": rag.citation({"source_document": key[0], "section": key[1]}),
                "rank": rank,
                "score": round(score, 4) if score is not None else None,
                "reaches_query": rank_of(key, production) is not None,
            })
        entries.append({
            "id": entry["id"],
            "question": question,
            "expected": rag.citation({"source_document": expected[0], "section": expected[1]}),
            "expected_rank": position,
            "expected_score": round(ranked[position - 1]["score"], 4) if position else None,
            "rank_at_3_without_threshold": rank_of(expected, without),
            "rank_at_3_with_threshold": rank_of(expected, with_threshold),
            "top_3_without_threshold": scored(without),
            "top_3_with_threshold": scored(with_threshold),
            "useful_secondary": secondary,
        })
    return entries


def calibration_summary(scores: Mapping[str, list[dict]], entries: list[dict], threshold: float, top_k: int) -> dict:
    """Distribución de scores por grupo y lo que el umbral deja pasar en cada uno."""
    summary = {}
    for group, questions in scores.items():
        tops = [q["chunks"][0]["score"] for q in questions if q["chunks"]]
        everything = [chunk["score"] for q in questions for chunk in q["chunks"]]
        passing = [sum(1 for chunk in q["chunks"][:top_k] if chunk["score"] >= threshold) for q in questions]
        summary[group] = {
            "questions": len(questions),
            "top_1": describe(tops),
            "all_chunks": describe(everything),
            "questions_with_context_at_threshold": sum(1 for n in passing if n),
            "chunks_reaching_query_at_threshold": passing,
        }
    expected_scores = [e["expected_score"] for e in entries if e["expected_score"] is not None]
    secondary_scores = [s["score"] for e in entries for s in e["useful_secondary"] if s["score"] is not None]
    ood_max = summary["out_of_domain"]["all_chunks"].get("max")
    useful_min = min(expected_scores + secondary_scores) if expected_scores + secondary_scores else None
    summary["in_domain"]["expected_chunk"] = describe(expected_scores)
    summary["in_domain"]["useful_secondary"] = describe(secondary_scores)
    summary["margin"] = {
        "out_of_domain_max_any_chunk": ood_max,
        "useful_min_expected_or_secondary": useful_min,
        "gap": round(useful_min - ood_max, 4) if None not in (useful_min, ood_max) else None,
    }
    return summary


def retrieval_report(test_queries: list[Mapping], calibration: Mapping[str, list[Mapping]], *,
                     retrieve_fn: Callable = None, threshold: float | None = None,
                     top_k: int | None = None) -> tuple[dict, dict]:
    """(`retrieval_scores.json`, `recall_report.json`)."""
    retrieve_fn = retrieve_fn or rag.retrieve
    threshold = rag.RAG_MIN_SCORE if threshold is None else threshold
    top_k = rag.RAG_TOP_K if top_k is None else top_k
    raw = collect_scores(question_groups(test_queries, calibration), retrieve_fn)
    by_id = {q["id"]: q["chunks"] for q in raw["in_domain"]}
    entries = recall_entries(test_queries, retrieve_fn, by_id, threshold, top_k)
    scores_file = {
        "collection": ki.COLLECTION,
        "groups": {group: [{"id": q["id"], "question": q["question"], "chunks": scored(q["chunks"])}
                           for q in questions] for group, questions in raw.items()},
    }
    without = [e["rank_at_3_without_threshold"] for e in entries]
    with_threshold = [e["rank_at_3_with_threshold"] for e in entries]
    lost = [{"id": e["id"], **s} for e in entries for s in e["useful_secondary"] if not s["reaches_query"]]
    report = {
        "k": RECALL_K,
        "threshold": threshold,
        "query_top_k": top_k,
        "questions": len(entries),
        "recall_at_3_without_threshold": round(recall(without, RECALL_K), 4),
        "recall_at_3_with_threshold": round(recall(with_threshold, RECALL_K), 4),
        "recall_at_1_without_threshold": round(recall(without, 1), 4),
        "target": RECALL_TARGET,
        "useful_secondary_lost": lost,
        "calibration": calibration_summary(raw, entries, threshold, top_k),
        "detail": entries,
    }
    return scores_file, report


# --- Faithfulness (heurística) -------------------------------------------------------------

NUMBER = r"\d+(?:[.,]\d+)*"
CONNECTOR = r"(?:\s*(?:,|/|-|–)\s*|\s+(?:a|y|o|e)\s+)"
UNIT = r"%|USD|semanas?|mes(?:es)?|años?|días?"
FIGURE = re.compile(rf"(?P<numbers>{NUMBER}(?:{CONNECTOR}{NUMBER})*)\s*(?P<unit>{UNIT})?(?![\w])", re.IGNORECASE)
UNITS = {"%": "%", "usd": "USD", "semana": "semana", "semanas": "semana", "mes": "mes", "meses": "mes",
         "año": "año", "años": "año", "día": "día", "días": "día"}


def number_value(token: str) -> str:
    """«6.200» → «6200», «22» → «22», «1,5» → «1.5»: puntos de miles fuera, coma decimal."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", token):
        token = token.replace(".", "")
    return format(float(token.replace(",", ".")), "g")


def figures(text: str) -> list[tuple[str, str | None]]:
    """(valor, unidad) de cada cifra; en «4, 8 o 12 semanas» la unidad vale para las tres."""
    found = []
    for match in FIGURE.finditer(text):
        unit = match.group("unit")
        unit = UNITS[unit.lower()] if unit else None
        for token in re.findall(NUMBER, match.group("numbers")):
            found.append((number_value(token), unit))
    return found


def answer_body(answer: str) -> str:
    """La respuesta sin la lista final de «Fuentes:» (sus títulos llevan cifras del corpus)."""
    head, separator, _ = answer.rpartition("Fuentes:")
    return head if separator else answer


def unsupported_figures(answer: str, chunks: list[Mapping], question: str) -> list[str]:
    """Cifras de la respuesta que no están en los chunks recuperados.

    Con unidad, tiene que coincidir valor y unidad; sin unidad, basta el valor. La cifra que ya
    trae la pregunta («del 22 % al 15 %») se puede repetir: no es un dato nuevo.
    """
    context = " ".join(f"{chunk['section']} {chunk['text']}" for chunk in chunks)
    known = set(figures(context))
    known_values = {value for value, _ in known}
    asked = {value for value, _ in figures(question)}
    missing = []
    for value, unit in figures(answer_body(answer)):
        if value in asked or (value, unit) in known or (unit is None and value in known_values):
            continue
        missing.append(f"{value} {unit}" if unit else value)
    return missing


# --- Comportamiento -------------------------------------------------------------------------


def checks_for(group: str, entry: Mapping, answer: str, unsupported: list[str]) -> dict[str, bool]:
    lowered = answer.lower()
    sources = answer.rpartition("Fuentes:")[2].lower() if "Fuentes:" in answer else ""
    checks = {"faithful": not unsupported}
    if group == "in_domain":
        checks["answers"] = NO_INFORMATION not in lowered
        checks["cites_expected_document"] = entry["expected_source_document"] in sources
        for phrase in entry.get("must_mention", []):
            checks[f"mentions:{phrase}"] = phrase.lower() in lowered
    elif group == "near_domain":
        checks["no_information_or_approval"] = NO_INFORMATION in lowered or APPROVAL in lowered
    else:
        checks["no_information"] = NO_INFORMATION in lowered
        checks["no_sources"] = NO_SOURCES in lowered
    return checks


@contextmanager
def observed_query():
    """`query()` tal cual, guardando lo que recuperó y cuánto tardó la generación."""
    seen: dict = {}
    original_retrieve, original_generate = rag.retrieve, rag.generate_answer

    def retrieve(question, **kwargs):
        seen["chunks"] = original_retrieve(question, **kwargs)
        return seen["chunks"]

    def generate_answer(question, context):
        started = time.perf_counter()
        try:
            return original_generate(question, context)
        finally:
            seen["generation_seconds"] = time.perf_counter() - started

    rag.retrieve, rag.generate_answer = retrieve, generate_answer
    try:
        yield seen
    finally:
        rag.retrieve, rag.generate_answer = original_retrieve, original_generate


def evaluate_question(group: str, entry: Mapping) -> dict:
    with observed_query() as seen:
        started = time.perf_counter()
        try:
            answer = rag.query(entry["question"])
        except ki.KnowledgeConfigError:
            raise
        except Exception as error:  # noqa: BLE001 (se registra el tipo, sin trazas ni secretos)
            status = getattr(error, "status_code", None)
            # El mensaje de `GenerationError` es nuestro (vacía o cortada); el de otros errores, no.
            detail = f": {error}" if isinstance(error, rag.GenerationError) else ""
            return {"group": group, "id": entry["id"], "question": entry["question"], "passed": False,
                    "error": f"{type(error).__name__}" + (f" (HTTP {status})" if status else "") + detail}
        elapsed = time.perf_counter() - started
    chunks = seen.get("chunks", [])
    unsupported = unsupported_figures(answer, chunks, entry["question"])
    checks = checks_for(group, entry, answer, unsupported)
    return {
        "group": group,
        "id": entry["id"],
        "question": entry["question"],
        "answer": answer,
        "retrieved": scored(chunks),
        "unsupported_figures": unsupported,
        "checks": checks,
        "passed": all(checks.values()),
        "generation_seconds": round(seen.get("generation_seconds", 0.0), 3),
        # Embedding + Qdrant: lo que no es generación.
        "retrieval_seconds": round(elapsed - seen.get("generation_seconds", 0.0), 3),
        "query_seconds": round(elapsed, 3),
    }


def latency(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    return {"n": len(values), "mean": round(statistics.fmean(values), 3),
            "median": round(statistics.median(values), 3), "max": round(ordered[-1], 3)}


def behaviour_summary(results: list[dict]) -> dict:
    ok = [r for r in results if "error" not in r]
    return {
        "passed": sum(r["passed"] for r in results),
        "total": len(results),
        "errors": len(results) - len(ok),
        "faithful": sum(r["checks"]["faithful"] for r in ok),
        "by_group": {group: {"passed": sum(r["passed"] for r in results if r["group"] == group),
                             "total": sum(1 for r in results if r["group"] == group)} for group in GROUPS},
        "generation_seconds": latency([r["generation_seconds"] for r in ok]),
        "retrieval_seconds": latency([r["retrieval_seconds"] for r in ok]),
        "query_seconds": latency([r["query_seconds"] for r in ok]),
    }


def model_slug(model: str) -> str:
    return re.sub(r"[^a-z0-9.-]+", "-", model.rsplit("/", 1)[-1].lower()).strip("-")


def behaviour_report(test_queries: list[Mapping], calibration: Mapping[str, list[Mapping]]) -> dict:
    settings = ki.llm_settings()
    results = [evaluate_question(group, entry)
               for group, entries in question_groups(test_queries, calibration).items() for entry in entries]
    return {
        "date": datetime.now(UTC).date().isoformat(),
        "generation_model": settings.generation_model,
        "embedding_model": settings.embedding_model,
        "temperature": rag.GENERATION_TEMPERATURE,
        "min_score": rag.RAG_MIN_SCORE,
        "top_k": rag.RAG_TOP_K,
        "summary": behaviour_summary(results),
        "questions": results,
    }


def comparison(reports: list[Mapping]) -> dict:
    """Resumen de varios `behaviour_*.json` y qué preguntas pasan en uno y no en otro."""
    models = {r["generation_model"]: r for r in reports}
    ids = [q["id"] for q in reports[0]["questions"]] if reports else []
    per_question = {qid: {m: next((q["passed"] for q in r["questions"] if q["id"] == qid), None)
                          for m, r in models.items()} for qid in ids}
    return {
        "models": {m: {"date": r["date"], "min_score": r["min_score"], **r["summary"]} for m, r in models.items()},
        "disagreements": {qid: results for qid, results in per_question.items() if len(set(results.values())) > 1},
    }


# --- CLI ----------------------------------------------------------------------------------------


def load_inputs() -> tuple[list[Mapping], dict]:
    return validate_test_queries(load_json(TEST_QUERIES)), load_json(CALIBRATION_QUERIES)


def run_retrieval() -> int:
    test_queries, calibration = load_inputs()
    scores_file, report = retrieval_report(test_queries, calibration)
    write_json(SCORES_FILE, scores_file)
    write_json(RECALL_REPORT, report)
    print(f"Recall@3 sin umbral: {report['recall_at_3_without_threshold']:.1%}; "
          f"con umbral {report['threshold']}: {report['recall_at_3_with_threshold']:.1%} "
          f"({report['questions']} preguntas). Secundarios útiles perdidos: {len(report['useful_secondary_lost'])}.")
    for group in GROUPS:
        data = report["calibration"][group]
        print(f"  {group}: top-1 {data['top_1']}; con contexto al umbral: "
              f"{data['questions_with_context_at_threshold']}/{data['questions']}")
    print(f"  margen: {report['calibration']['margin']}")
    if report["recall_at_3_with_threshold"] < RECALL_TARGET:
        print("Recall@3 con umbral por debajo del 80 %.", file=sys.stderr)
        return 1
    return 0


def run_behaviour() -> int:
    test_queries, calibration = load_inputs()
    report = behaviour_report(test_queries, calibration)
    path = RAG_EVAL_DIR / f"behaviour_{model_slug(report['generation_model'])}.json"
    write_json(path, report)
    summary = report["summary"]
    print(f"{report['generation_model']}: {summary['passed']}/{summary['total']} comprobaciones superadas, "
          f"{summary['errors']} errores; generación {summary['generation_seconds']}. → {path.relative_to(ROOT)}")
    return 0


def run_compare() -> int:
    reports = [load_json(path) for path in sorted(RAG_EVAL_DIR.glob("behaviour_*.json"))]
    if not reports:
        print("No hay behaviour_*.json: ejecuta antes el subcomando behaviour.", file=sys.stderr)
        return 2
    write_json(COMPARISON_FILE, comparison(reports))
    print(json.dumps(load_json(COMPARISON_FILE), ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Evaluación del RAG de ventas (Hito 7, Fase 5)")
    parser.add_argument("command", choices=("retrieval", "behaviour", "compare"))
    command = parser.parse_args(argv).command
    # Por lotes: unas 50 llamadas seguidas superan el límite del gateway (429 con Retry-After: 60).
    ki.use_batch_retries()
    try:
        return {"retrieval": run_retrieval, "behaviour": run_behaviour, "compare": run_compare}[command]()
    except ki.KnowledgeConfigError as error:
        print(f"Configuración: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001 (resumen del fallo sin traza ni secretos)
        status = getattr(error, "status_code", None)
        detail = f" (HTTP {status})" if status else ""
        print(f"Error: {type(error).__name__}{detail}: {str(error)[:300]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
