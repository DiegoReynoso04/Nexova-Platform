"""Generadores de la respuesta a RFPs (Hito 9, Parte 2): qué reciben, qué devuelven y qué no pueden colar.

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_rfp_generators.py -W error
"""

import inspect

import pytest
from nexova_shared.rfp import Currency, DepartmentId
from rfp_intake.errors import InvalidAgentOutputError
from rfp_response import generators as package
from rfp_response.compliance import ComplianceInput, evaluate_compliance
from rfp_response.generators import GENERATORS, SectionBrief, capacitacion, common, seleccion, soporte
from rfp_response.policies import Excerpt, usable_excerpts
from rfp_response.section import SectionOrder, section_orders
from rfp_response_support import ASPECTS, CAPACITACION, CLIENT, GOOD_BODY, QUESTIONS, SELECCION, SOPORTE, handoff, order_for
from rfp_support import ScriptedModel

ALL = [SELECCION, CAPACITACION, SOPORTE]


def answer(body, questions=(), sources=()):
    return {"body": body, "open_questions": list(questions), "used_sources": list(sources)}


def generate(department, output=None, **brief):
    order = brief.pop("order", None) or order_for(department)
    model = ScriptedModel({GENERATORS[department].agent: output or answer(GOOD_BODY[department])})
    return GENERATORS[department].generate(model, SectionBrief(order=order, **brief)), model


def test_each_department_has_its_own_generator_and_prompt():
    assert set(GENERATORS) == set(DepartmentId)
    assert {GENERATORS[item].agent for item in ALL} == {f"generate_{item.value}" for item in ALL}
    assert len({module.SYSTEM for module in (seleccion, capacitacion, soporte)}) == 3
    assert len({GENERATORS[item].generate for item in ALL}) == 3


def test_each_prompt_carries_the_briefing_rules_of_its_department():
    for module in (seleccion, capacitacion, soporte):
        assert "garantía de satisfacción de Nexova de 90 días" in module.SYSTEM
    assert "15 días hábiles" in seleccion.SYSTEM and "15 días hábiles" not in capacitacion.SYSTEM + soporte.SYSTEM
    assert "SLA de respuesta de 24 horas" in soporte.SYSTEM and "SLA" not in seleccion.SYSTEM + capacitacion.SYSTEM


@pytest.mark.parametrize("department", ALL)
def test_a_generator_only_sees_its_own_part_of_the_handoff(department):
    order = next(order for order in section_orders(handoff(*ALL)) if order.department_id is department)
    _, model = generate(department, order=order)
    prompt = model.requests[0].user
    for other in ALL:
        for _, label, value in ASPECTS[other]:
            assert (f"{label}: {value}" in prompt) is (other is department)
        assert (QUESTIONS[other][0] in prompt) is (other is department)
    assert CLIENT in prompt and "EUR" in prompt


def test_nothing_points_a_generator_to_the_document():
    """La entrada es el handoff: ni la ruta del PDF ni el Markdown están en lo que recibe, ni en el código."""
    fields = set(SectionOrder.__dataclass_fields__) | set(SectionBrief.__dataclass_fields__)
    assert not {name for name in fields if "pdf" in name or "path" in name or "document" in name or "markdown" in name}
    for module in (package, common, seleccion, capacitacion, soporte):
        source = inspect.getsource(module)
        assert "raw_pdf_path" not in source and "markitdown" not in source and "open(" not in source


def test_only_the_active_departments_get_an_order():
    assert [order.department_id for order in section_orders(handoff(SOPORTE))] == [SOPORTE]
    assert [order.department_id for order in section_orders(handoff(SELECCION, CAPACITACION))] == [SELECCION, CAPACITACION]


def test_the_feedback_and_the_previous_draft_reach_the_next_iteration():
    first, model = generate(SOPORTE)
    assert "borrador anterior" not in model.requests[0].user
    point = "- Falta el SLA de respuesta de 24 horas."
    _, model = generate(SOPORTE, previous_text=first.text, feedback=point)
    assert point in model.requests[0].user
    assert first.body in model.requests[0].user


def test_the_open_questions_of_the_handoff_are_always_in_the_draft():
    draft, _ = generate(CAPACITACION)
    assert draft.text.startswith(draft.body)
    assert draft.text.endswith("Pendiente de confirmar:\n- ¿La formación debe ser presencial, en línea o mixta?")


def test_a_new_question_cannot_smuggle_a_figure_a_currency_or_a_client():
    proposed = ["¿Qué días prefieren?", "¿Os encajan 12 sesiones?", "¿Preferís pagar en USD?", "¿Como en el caso de Bodegas Rueda?",
                "No es una pregunta", "¿La formación debe ser presencial, en línea o mixta?"]
    draft, _ = generate(CAPACITACION, answer(GOOD_BODY[CAPACITACION], proposed))
    assert draft.open_questions == ["¿La formación debe ser presencial, en línea o mixta?", "¿Qué días prefieren?"]


def test_an_invented_figure_does_not_pass_the_evaluation():
    invented = GOOD_BODY[SELECCION].replace("15 días hábiles", "15 días hábiles, con 120 horas de consultoría")
    draft, _ = generate(SELECCION, answer(invented))
    order = order_for(SELECCION)
    result = evaluate_compliance(ComplianceInput(SELECCION, draft.body, order.currency, order.client_name, (*order.facts(), *draft.source_texts)))
    assert result.rule_ids == ["no-invented-figures"]


def test_an_unknown_headquarters_becomes_a_question_and_no_currency():
    order = order_for(SELECCION, client_hq=None)
    draft, model = generate(SELECCION, order=order)
    assert order.currency is None
    assert "no menciones ninguna moneda" in model.requests[0].user
    assert common.HQ_QUESTION in draft.open_questions


def test_only_the_cited_excerpts_support_a_figure():
    excerpts = (Excerpt("precios.md › Formación", "Programa de 8 semanas."), Excerpt("servicios.md › Formación", "Modalidad híbrida."))
    draft, model = generate(CAPACITACION, answer(GOOD_BODY[CAPACITACION], sources=["p1", "P9"]), excerpts=excerpts)
    assert "[P1] Programa de 8 semanas." in model.requests[0].user
    assert (draft.sources, draft.source_texts) == (["precios.md › Formación"], ["Programa de 8 semanas."])
    assert "precios.md" not in draft.text


def test_the_policies_that_contradict_the_briefing_are_not_offered():
    chunk = {"citation": "tarifas.md", "text": (
        "- Tarifa estándar: 22% del salario.\n- Desde 3.500 USD por\n  grupo.\n- Garantía de reemplazo de 6 meses.\n\nGrupos grandes: a medida.")}
    assert usable_excerpts([chunk], Currency.EUR) == [Excerpt("tarifas.md", "- Tarifa estándar: 22% del salario.\nGrupos grandes: a medida.")]
    assert "3.500 USD" in usable_excerpts([chunk], Currency.USD)[0].text
    assert "USD" not in usable_excerpts([chunk], None)[0].text
    assert usable_excerpts([{"citation": "x", "text": "Garantía de 6 meses."}], Currency.USD) == []


def test_the_draft_is_plain_text():
    draft, _ = generate(SOPORTE, answer("## Soporte\n\n**Nexova** pondrá 9 agentes.\n\n\n\nFin."))
    assert draft.body == "Soporte\n\nNexova pondrá 9 agentes.\n\nFin."


def test_an_unusable_answer_is_asked_once_more():
    draft, model = generate(SOPORTE, ["no es JSON", answer(GOOD_BODY[SOPORTE])])
    assert draft.body == GOOD_BODY[SOPORTE] and len(model.requests) == 2
    with pytest.raises(InvalidAgentOutputError):
        generate(SOPORTE, {"open_questions": []})
