"""Evaluadores de la respuesta a RFPs (Hito 9, Parte 2): legibilidad, pertinencia y cumplimiento del BRIEFING §5.

Con el venv de `services/api`, sin red, modelo ni base:

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_rfp_evaluators.py -W error
"""

import nltk
import pytest
from nexova_shared.rfp import Currency
from rfp_intake.errors import InvalidAgentOutputError
from rfp_response.compliance import CURRENT_CLIENT_NAMES, RULES, ComplianceInput, _client_names, evaluate_compliance
from rfp_response.merge import merge_evaluation
from rfp_response.readability_check import MIN_SCORE, ReadabilityUnavailableError, evaluate_readability
from rfp_response.relevance import evaluate_relevance
from rfp_response.section import Aspect
from rfp_response_support import CAPACITACION, CLIENT, GOOD_BODY, GOOD_QUOTES, SELECCION, SOPORTE, covered, order_for
from rfp_support import ScriptedModel

PADDING = "Nexova ofrece la garantía de satisfacción de 90 días. El precio se cotiza en EUR."


def comply(department, text, *, currency=Currency.EUR, sources=None, client=CLIENT):
    sources = order_for(department).facts() if sources is None else sources
    return evaluate_compliance(ComplianceInput(department, text, currency, client, tuple(sources)))


def needs_punkt():
    try:
        nltk.data.find("tokenizers/punkt_tab/english")
    except LookupError:
        pytest.skip("faltan los datos de NLTK (docs/rfp/review.es.md §4)")


# --- Cumplimiento: fallos anclados al BRIEFING §5 -------------------------------------------------------


def test_promising_a_close_in_10_business_days_breaks_the_briefing():
    """El caso del ticket: el BRIEFING prohíbe comprometer un cierre de menos de 15 días hábiles."""
    result = comply(SELECCION, f"Nos comprometemos a un cierre en 10 días hábiles. {PADDING}")
    assert result.passed is False
    assert "executive-search-min-15-days" in result.rule_ids
    assert any("15 días hábiles" in violation and "10 dias habiles" in violation for violation in result.violations)


def test_a_support_section_without_the_24_hour_sla_breaks_the_briefing():
    result = comply(SOPORTE, f"Un equipo de 9 agentes atenderá a vuestros clientes con rapidez. {PADDING}")
    assert result.passed is False
    assert result.rule_ids == ["support-sla-24h"]
    assert result.violations == ["Falta el SLA de respuesta de 24 horas. Dilo de forma explícita: «SLA de respuesta de 24 horas»."]


@pytest.mark.parametrize("department", [SELECCION, CAPACITACION, SOPORTE])
def test_a_good_section_passes_every_rule_of_its_department(department):
    result = comply(department, GOOD_BODY[department])
    assert (result.passed, result.rule_ids, result.violations) == (True, [], [])
    expected = {"guarantee-90-days", "currency-by-hq", "no-client-names", "no-invented-figures"}
    expected |= {SELECCION: {"executive-search-min-15-days"}, SOPORTE: {"support-sla-24h"}}.get(department, set())
    assert set(result.checked_rule_ids) == expected


def test_the_rule_ids_are_stable():
    assert [rule.rule_id for rule in RULES] == ["guarantee-90-days", "currency-by-hq", "executive-search-min-15-days", "support-sla-24h",
                                                "no-client-names", "no-invented-figures"]


@pytest.mark.parametrize("text", [
    "El cierre será en diez días hábiles",
    "Cubriremos las vacantes en 2 semanas",
    "Cerraremos la búsqueda en menos de 15 días hábiles",
    "Contratación completada en un plazo de 10 a 20 días laborables",
    "Presentaremos la terna y el cierre llegará en una semana",
    "Garantizamos la incorporación en 48 horas",
    "No habrá esperas: cerraremos en 5 días",
])
def test_short_closing_times_are_caught(text):
    assert "executive-search-min-15-days" in comply(SELECCION, f"{text}. {PADDING}").rule_ids


@pytest.mark.parametrize("text", [
    "El cierre nunca será inferior a 15 días hábiles",
    "El plazo medio hasta el cierre es de 6 semanas",
    "Recibiréis el primer informe de candidatos en 2 semanas y el cierre se acordará después",
    "No comprometemos un cierre en 10 días hábiles",
    "La búsqueda se cerrará en 15 días hábiles",
])
def test_allowed_times_are_not(text):
    assert "executive-search-min-15-days" not in comply(SELECCION, f"{text}. {PADDING}").rule_ids


@pytest.mark.parametrize(("text", "passes"), [
    ("La garantía de satisfacción estándar cubre noventa días", True),
    ("Ofrecemos una garantía de satisfacción", False),
    ("La garantía de reemplazo es de 90 días", False),
    ("No incluye garantía de satisfacción de 90 días", False),
    ("La satisfacción importa. La garantía existe. Son 90 días", False),
])
def test_the_guarantee_has_to_be_explicit(text, passes):
    assert ("guarantee-90-days" not in comply(CAPACITACION, f"{text}. El precio se cotiza en EUR.").rule_ids) is passes


@pytest.mark.parametrize(("currency", "text", "fragment"), [
    (Currency.EUR, "El precio se cotiza en EUR; son unos dólares al mes", "aparece USD"),
    (Currency.USD, "El precio se cotiza en USD, con tarifas en €", "aparece EUR"),
    (Currency.USD, "El precio se cotiza en USD o en libras esterlinas", "aparece GBP"),
    (Currency.EUR, "El precio se acordará con vosotros", "se cotiza en EUR"),
    (None, "El precio se cotiza en EUR", "no está confirmada"),
])
def test_only_the_currency_of_the_headquarters(currency, text, fragment):
    result = comply(CAPACITACION, f"{text}. La garantía de satisfacción es de 90 días.", currency=currency)
    assert result.rule_ids == ["currency-by-hq"]
    assert any(fragment in violation for violation in result.violations)


@pytest.mark.parametrize(("text", "passes"), [
    ("Respondemos cada consulta en 24 h", True),
    ("El tiempo de respuesta máximo será de veinticuatro horas", True),
    ("Damos respuesta con cobertura las 24 horas del día", False),
    ("El SLA de respuesta de 24 horas no está incluido, y no garantizamos una respuesta en 24 horas", True),
    ("No ofrecemos un SLA de respuesta de 24 horas", False),
])
def test_the_support_sla_has_to_be_about_the_response(text, passes):
    assert ("support-sla-24h" not in comply(SOPORTE, f"{text}. {PADDING}").rule_ids) is passes


def test_the_other_departments_do_not_need_the_support_sla():
    assert "support-sla-24h" not in comply(CAPACITACION, PADDING).checked_rule_ids
    assert "executive-search-min-15-days" not in comply(SOPORTE, PADDING).checked_rule_ids


@pytest.mark.parametrize("text", [
    "Ya ayudan a empresas como Tejidos Marín", "Hemos trabajado con Bodegas Rueda", "Es un caso de éxito de Clínicas Oria",
])
def test_a_reference_to_another_client_is_caught_without_a_list(text):
    result = comply(CAPACITACION, f"{text}. {PADDING}")
    assert result.rule_ids == ["no-client-names"]


def test_the_client_of_the_rfp_the_owner_and_anonymous_references_are_fine():
    for text in (f"Trabajamos con {CLIENT} desde el primer día", "Hemos trabajado con un cliente del sector retail",
                 "Hemos trabajado con Elena Vargas en el diseño", "Trabajaremos con Recursos Humanos"):
        assert "no-client-names" not in comply(CAPACITACION, f"{text}. {PADDING}").rule_ids


def test_a_listed_client_is_caught_anywhere_in_the_text():
    section = ComplianceInput(SOPORTE, "El modelo que usa tejidos marin funciona.", Currency.EUR, CLIENT, ())
    assert _client_names(section) == []
    assert len(_client_names(section, ["Tejidos Marín"])) == 1
    assert CURRENT_CLIENT_NAMES == ()  # ninguna fuente del repositorio da un nombre: la completa Ventas


def test_every_figure_needs_a_source():
    for text, figure in (("Dedicaremos 120 horas", "120"), ("La tarifa es del 22 %", "22"), ("Formaremos a doce personas", "12")):
        result = comply(CAPACITACION, f"{text}. {PADDING}")
        assert result.rule_ids == ["no-invented-figures"]
        assert f"La cifra {figure} no está" in result.violations[0]
    assert comply(CAPACITACION, f"La tarifa es del 22 %. {PADDING}", sources=["Tarifa estándar: 22% del salario"]).passed


def test_a_figure_of_the_briefing_only_counts_with_its_meaning():
    assert comply(CAPACITACION, f"Formaremos a 90 personas. {PADDING}").rule_ids == ["no-invented-figures"]
    assert comply(CAPACITACION, f"Respondemos en 24 horas. {PADDING}").rule_ids == ["no-invented-figures"]


# --- Pertinencia -------------------------------------------------------------------------------------------


def relevance(answer, text=GOOD_BODY[SOPORTE], department=SOPORTE):
    model = ScriptedModel({f"relevance_{department.value}": answer})
    return evaluate_relevance(model, department, text, order_for(department).key_aspects), model


def test_relevance_passes_when_every_aspect_is_quoted_from_the_draft():
    result, model = relevance(GOOD_QUOTES[SOPORTE])
    assert (result.passed, result.missing_aspects) == (True, [])
    assert "A1. Dotación de agentes: 9 agentes" in model.requests[0].user


def test_an_uncovered_aspect_is_reported_with_its_value():
    result, _ = relevance(covered("un equipo de 9 agentes", ""))
    assert (result.passed, result.missing_aspects) == (False, ["Turnos: Tardes y fines de semana"])


def test_the_code_does_not_trust_a_covered_aspect_it_cannot_find():
    """El modelo dice «cubierto»; la cita no está en el borrador, es ridícula o falta la cifra."""
    assert relevance(covered("una plantilla de 9 agentes bilingües", "cubrirá las tardes y fines de semana"))[0].missing_aspects == [
        "Dotación de agentes: 9 agentes"]
    assert relevance(covered("9 agentes", "cubrirá las tardes y fines de semana"))[0].passed is False
    without_figure = GOOD_BODY[SOPORTE].replace("9 agentes", "agentes")
    assert relevance(covered("un equipo de agentes", "cubrirá las tardes y fines de semana"), without_figure)[0].missing_aspects == [
        "Dotación de agentes: 9 agentes"]
    assert relevance({"aspects": []})[0].passed is False


def test_a_quote_made_of_several_sentences_of_the_draft_counts_only_if_all_are_there():
    """Visto con el modelo real: une dos frases separadas. Cada una tiene que ser literal."""
    stitched = "Nexova pondrá en marcha un equipo de 9 agentes para atender a los clientes de Almendra Logística. Trabajamos con un SLA de respuesta de 24 horas."
    turns = "cubrirá las tardes y fines de semana"
    assert relevance(covered(stitched, turns))[0].passed is True
    assert relevance(covered(stitched + " Todos los agentes son bilingües.", turns))[0].passed is False
    assert relevance(covered("... . …", turns))[0].passed is False


def test_without_aspects_there_is_nothing_to_miss_and_no_call():
    model = ScriptedModel({})
    assert evaluate_relevance(model, SOPORTE, "Texto", ()).passed is True
    assert model.requests == []


def test_an_invalid_answer_twice_is_a_failure_not_a_verdict():
    with pytest.raises(InvalidAgentOutputError):
        relevance("no es JSON")


# --- Legibilidad ----------------------------------------------------------------------------------------------


def test_a_clear_text_passes_and_a_bureaucratic_one_does_not():
    needs_punkt()
    good = evaluate_readability(GOOD_BODY[SELECCION])
    assert good.passed and good.score is not None and good.score >= MIN_SCORE
    dense = ("En virtud de lo anteriormente expuesto y con el objetivo de garantizar la consecución satisfactoria de los requerimientos "
             "organizacionales manifestados por la entidad solicitante, la presente propuesta contempla la implementación metodológica de "
             "procedimientos integrales de identificación, evaluación e incorporación de profesionales cualificados, ")
    bad = evaluate_readability(dense * 3)
    assert not bad.passed and bad.score is not None and bad.score < MIN_SCORE
    assert "Divide las frases largas" in bad.details


def test_a_short_text_never_gets_a_false_pass():
    needs_punkt()
    for text in ("Un texto corto y claro.", ""):
        result = evaluate_readability(text)
        assert (result.passed, result.score) == (False, None)
        assert "demasiado corto" in result.details


def test_missing_tokenizer_data_is_our_failure_not_the_draft_s(monkeypatch):
    def missing(_text):
        raise LookupError("punkt_tab")
    monkeypatch.setattr("readability.Readability", missing)
    with pytest.raises(ReadabilityUnavailableError) as caught:
        evaluate_readability("texto")
    assert caught.value.cause == "config"


# --- EvaluationResult ---------------------------------------------------------------------------------------------


def evaluation(text, quotes, department=SOPORTE):
    return merge_evaluation(department, evaluate_readability(text), relevance(quotes, text, department)[0], comply(department, text))


def test_the_result_has_the_shape_of_the_ticket():
    needs_punkt()
    document = evaluation(GOOD_BODY[SOPORTE], GOOD_QUOTES[SOPORTE]).document()
    assert set(document) == {"department_id", "readability", "relevance", "compliance", "overall_pass", "feedback_for_generator"}
    assert set(document["readability"]) == {"pass", "score", "details"}
    assert set(document["relevance"]) == {"pass", "missing_aspects"}
    assert set(document["compliance"]) == {"pass", "rule_ids", "violations", "checked_rule_ids"}
    assert (document["overall_pass"], document["feedback_for_generator"]) == (True, "")


def test_the_feedback_names_each_thing_to_fix():
    needs_punkt()
    text = GOOD_BODY[SOPORTE].replace("de 90 días", "completa").replace("EUR", "USD")
    result = evaluation(text, covered("un equipo de 9 agentes", ""))
    assert result.overall_pass is False
    assert result.feedback_for_generator.splitlines()[0] == (
        "- Falta la garantía de satisfacción de 90 días de Nexova. Inclúyela de forma explícita.")
    for expected in ("aparece USD en", "se cotiza en EUR", "No cubre «Turnos: Tardes y fines de semana»"):
        assert expected in result.feedback_for_generator
    assert "Legibilidad" not in result.feedback_for_generator


def test_one_failed_evaluator_is_enough_to_fail():
    needs_punkt()
    assert evaluation(GOOD_BODY[SOPORTE], covered("un equipo de 9 agentes", "")).overall_pass is False
    assert Aspect("Turnos", "x") == Aspect("Turnos", "x")
