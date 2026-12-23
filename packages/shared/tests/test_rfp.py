"""Vocabulario y reglas de la recepción de RFPs (Hito 9): los del BRIEFING, escritos una sola vez."""

import unittest

from nexova_shared.rfp import (
    CURRENCY_BY_HQ,
    DEPARTMENTS,
    INITIAL_STATUS,
    INTAKE_STATUSES,
    MAX_ITERATIONS,
    OTHER_ASPECT,
    RESPONSE_STATUSES,
    ClientHq,
    Currency,
    DepartmentId,
    InvalidTransitionError,
    PipelineState,
    TicketStatus,
    currency_for,
    validate_transition,
)

from .support import REPO_ROOT

# Los nombres propios del BRIEFING §2.1 solo pueden estar en el vocabulario (y en tests y documentación).
OWNERS = ("Javier Almeida", "Elena Vargas", "Roberto Díaz")
RFP_CODE = (
    REPO_ROOT / "services" / "api" / "app" / "modules" / "rfp",
    REPO_ROOT / "data" / "pipelines" / "rfp_intake",
    REPO_ROOT / "data" / "pipelines" / "rfp_response",
    REPO_ROOT / "services" / "task_queue",
    REPO_ROOT / "packages" / "shared" / "nexova_shared" / "rfp",
)


class DepartmentTests(unittest.TestCase):
    def test_the_three_departments_of_the_briefing_with_their_owners(self):
        self.assertEqual(
            {department.id.value: (department.name, department.owner) for department in DEPARTMENTS.values()},
            {
                "seleccion": ("Talent Selection Operations", "Javier Almeida"),
                "capacitacion": ("Corporate Training", "Elena Vargas"),
                "soporte": ("Customer Support (outsourcing)", "Roberto Díaz"),
            },
        )
        self.assertEqual(set(DEPARTMENTS), set(DepartmentId))

    def test_every_department_has_one_volume_aspect_and_unique_keys(self):
        for department in DEPARTMENTS.values():
            keys = [aspect.key for aspect in department.aspects]
            with self.subTest(department=department.id):
                self.assertEqual(len(keys), len(set(keys)))
                self.assertNotIn(OTHER_ASPECT, keys)
                self.assertEqual(sum(aspect.needs_figure for aspect in department.aspects), 1)
                self.assertIsNone(department.aspect("inexistente"))
                self.assertEqual(department.aspect(keys[0]), department.aspects[0])

    def test_the_missing_questions_carry_no_figure(self):
        """Una pregunta fija no puede sugerir una cifra que la RFP no trae."""
        for department in DEPARTMENTS.values():
            for aspect in department.aspects:
                with self.subTest(aspect=aspect.key):
                    self.assertFalse(any(character.isdigit() for character in aspect.missing_question))

    def test_the_owners_are_written_only_once_in_the_code(self):
        for owner in OWNERS:
            files = [path.relative_to(REPO_ROOT).as_posix() for folder in RFP_CODE for path in folder.rglob("*.py")
                     if owner in path.read_text(encoding="utf-8")]
            with self.subTest(owner=owner):
                self.assertEqual(files, ["packages/shared/nexova_shared/rfp/vocabulary.py"])


class StatusTests(unittest.TestCase):
    ALLOWED = {
        ("analizando", "descartado"),
        ("analizando", "analisis_completo"),
        ("analisis_completo", "generando_borrador"),
        ("generando_borrador", "en_evaluacion"),
        ("en_evaluacion", "needs_human_review"),
    }

    def test_the_iteration_limit(self):
        self.assertEqual(MAX_ITERATIONS, 3)

    def test_only_the_statuses_of_parts_1_and_2(self):
        self.assertEqual([status.value for status in INTAKE_STATUSES], ["analizando", "descartado", "analisis_completo"])
        self.assertEqual([status.value for status in RESPONSE_STATUSES], ["generando_borrador", "en_evaluacion", "needs_human_review"])
        self.assertEqual([*INTAKE_STATUSES, *RESPONSE_STATUSES], list(TicketStatus))
        self.assertEqual(INITIAL_STATUS, TicketStatus.ANALIZANDO)
        self.assertEqual([state.value for state in PipelineState], ["queued", "running", "failed"])

    def test_transitions(self):
        for current, target in self.ALLOWED:
            with self.subTest(current=current, target=target):
                self.assertEqual(validate_transition(current, target), target)

    def test_everything_else_is_rejected(self):
        for current in TicketStatus:
            for target in TicketStatus:
                if (current.value, target.value) in self.ALLOWED:
                    continue
                with self.subTest(current=current, target=target), self.assertRaises(InvalidTransitionError):
                    validate_transition(current, target)
        with self.assertRaises(InvalidTransitionError):
            validate_transition("analizando", "esperando_aprobación")


class CurrencyTests(unittest.TestCase):
    def test_the_currency_comes_from_the_headquarters(self):
        self.assertEqual(currency_for("España"), Currency.EUR)
        self.assertEqual(currency_for(ClientHq.MIAMI), Currency.USD)
        self.assertEqual(set(CURRENCY_BY_HQ), set(ClientHq))

    def test_no_headquarters_no_currency(self):
        self.assertIsNone(currency_for(None))

    def test_an_unknown_headquarters_is_an_error_not_a_guess(self):
        with self.assertRaises(ValueError):
            currency_for("Lisboa")


if __name__ == "__main__":
    unittest.main()
