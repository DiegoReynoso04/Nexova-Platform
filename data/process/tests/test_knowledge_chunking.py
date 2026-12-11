"""Chunking de la base de conocimiento (Hito 7). Casos sintéticos y el corpus real de `docs/`."""

import ast
import sys
import unittest
from pathlib import Path

from knowledge_chunking import SECTION_SEPARATOR, Chunk, ChunkingError, chunk_markdown

MODULE_PATH = Path(__file__).resolve().parents[1] / "knowledge_chunking.py"
CORPUS_DIR = Path(__file__).resolve().parents[3] / "docs" / "company-knowledge-base"
CORPUS = {
    "service-lines": "nexova-service-lines.es.md",
    "pricing-model": "nexova-pricing-model.es.md",
    "hiring-process-sla": "nexova-hiring-process-sla.es.md",
    "objection-handling": "nexova-objection-handling.es.md",
}


def flat(text: str) -> str:
    """Texto sin el ajuste de línea del Markdown, para buscar frases que cruzan líneas."""
    return " ".join(text.split())


class SyntheticDocumentTests(unittest.TestCase):
    def test_requires_a_level_one_title(self):
        for markdown in ("", "\n\n", "Sin título\n\nTexto.", "## Subtítulo\n\nTexto."):
            with self.subTest(markdown=markdown), self.assertRaises(ChunkingError):
                chunk_markdown(markdown)

    def test_a_title_without_content_is_an_error(self):
        with self.assertRaises(ChunkingError):
            chunk_markdown("# Solo título\n\n")

    def test_labelled_block_keeps_every_condition_and_takes_its_label(self):
        chunks = chunk_markdown("# Tarifas\n\nPlan A:\n- Precio: 10.\n- Pago: 50/50,\n  al final.\n\nPlan B:\n- Precio: 20.\n")
        self.assertEqual([c.section for c in chunks], ["Tarifas › Plan A", "Tarifas › Plan B"])
        self.assertEqual(chunks[0].text, "Plan A:\n- Precio: 10.\n- Pago: 50/50,\n  al final.")

    def test_lead_line_joins_the_following_bullet_list(self):
        chunks = chunk_markdown("# Doc\n\nPlazos por perfil:\n\n- A: 2 semanas.\n- B: 3 semanas.\n\nOtro párrafo.\n")
        self.assertEqual([c.section for c in chunks], ["Doc › Plazos por perfil", "Doc › Otro párrafo"])
        self.assertEqual(chunks[0].text, "Plazos por perfil:\n\n- A: 2 semanas.\n- B: 3 semanas.")

    def test_a_paragraph_opening_with_a_demonstrative_stays_with_the_previous_rule(self):
        chunks = chunk_markdown("# Doc\n\nPlazos:\n\n- A: 2 semanas.\n\nEstos plazos son promedios.\n\nOtra regla.\n")
        self.assertEqual(len(chunks), 2)
        self.assertTrue(chunks[0].text.endswith("Estos plazos son promedios."))
        self.assertEqual(chunks[0].section, "Doc › Plazos")

    def test_numbered_items_share_the_lead_and_the_closing_paragraph(self):
        markdown = "# Servicios\n\nHay dos líneas:\n\n1. Uno: primera línea.\n\n2. Dos: segunda\n   línea.\n\nSe contratan por separado.\n"
        chunks = chunk_markdown(markdown)
        self.assertEqual([c.section for c in chunks], ["Servicios › Uno", "Servicios › Dos"])
        for chunk in chunks:
            self.assertTrue(chunk.text.startswith("Hay dos líneas:\n\n"))
            self.assertTrue(chunk.text.endswith("\n\nSe contratan por separado."))
        self.assertIn("2. Dos: segunda\n   línea.", chunks[1].text)

    def test_quoted_objection_keeps_its_answer_and_is_titled_by_the_objection(self):
        chunks = chunk_markdown('# Objeciones\n\n"Es caro."\nRespuesta: no.\n\n"¿Y si no me gusta?"\nRespuesta: otra ronda.\n')
        self.assertEqual([c.section for c in chunks], ["Objeciones › Es caro", "Objeciones › ¿Y si no me gusta?"])
        self.assertEqual(chunks[1].text, '"¿Y si no me gusta?"\nRespuesta: otra ronda.')

    def test_untitled_paragraph_is_titled_by_its_first_literal_words(self):
        chunks = chunk_markdown("# Doc\n\nNo hay garantía para casos raros (por ejemplo, uno).\n")
        self.assertEqual(chunks[0].section, "Doc › No hay garantía para casos raros")

    def test_a_long_title_is_cut_at_a_word_boundary(self):
        words = " ".join(f"palabra{i}" for i in range(40))
        section = chunk_markdown(f"# Doc\n\n{words}\n")[0].section
        title = section.split(SECTION_SEPARATOR, 1)[1]
        self.assertTrue(title.endswith("…"))
        self.assertTrue(words.startswith(title[:-1]))
        self.assertLessEqual(len(title), 121)

    def test_chunk_indexes_are_consecutive_and_the_output_is_deterministic(self):
        markdown = "# Doc\n\nA.\n\nB.\n\nC.\n"
        first, second = chunk_markdown(markdown), chunk_markdown(markdown)
        self.assertEqual(first, second)
        self.assertEqual([c.chunk_index for c in first], [0, 1, 2])
        self.assertIsInstance(first[0], Chunk)

    def test_windows_line_endings_give_the_same_chunks(self):
        markdown = "# Doc\n\nPlan:\n- Uno.\n\nOtro.\n"
        self.assertEqual(chunk_markdown(markdown.replace("\n", "\r\n")), chunk_markdown(markdown))


@unittest.skipUnless(CORPUS_DIR.is_dir(), "docs/company-knowledge-base no está en este checkout (p. ej. en la imagen)")
class RealCorpusTests(unittest.TestCase):
    """El corpus copiado del syllabus (docs/company-knowledge-base/README.md)."""

    @classmethod
    def setUpClass(cls):
        cls.texts = {name: (CORPUS_DIR / file).read_text(encoding="utf-8") for name, file in CORPUS.items()}
        cls.chunks = {name: chunk_markdown(text) for name, text in cls.texts.items()}

    def chunk_with(self, document: str, phrase: str) -> Chunk:
        matches = [c for c in self.chunks[document] if phrase in flat(c.text)]
        self.assertEqual(len(matches), 1, f"{phrase!r} debería estar en un solo chunk de {document}")
        return matches[0]

    def test_expected_chunk_counts_and_at_least_three_per_document(self):
        counts = {name: len(chunks) for name, chunks in self.chunks.items()}
        self.assertEqual(counts, {"service-lines": 3, "pricing-model": 3, "hiring-process-sla": 3, "objection-handling": 4})
        self.assertTrue(all(count >= 3 for count in counts.values()))

    def test_sections_are_the_document_title_and_a_literal_title(self):
        for name, chunks in self.chunks.items():
            document_title = self.texts[name].splitlines()[0].removeprefix("# ").strip()
            sections = [c.section for c in chunks]
            self.assertEqual(len(set(sections)), len(sections), f"secciones repetidas en {name}")
            for section in sections:
                head, title = section.split(SECTION_SEPARATOR, 1)
                self.assertEqual(head, document_title)
                self.assertIn(title, flat(self.texts[name]), f"título inventado en {name}: {title!r}")

    def test_no_line_is_lost_or_rewritten(self):
        for name, chunks in self.chunks.items():
            source_lines = [line.rstrip() for line in self.texts[name].splitlines()[1:] if line.strip()]
            chunk_lines = {line for c in chunks for line in c.text.splitlines() if line.strip()}
            self.assertEqual(set(source_lines), chunk_lines, name)

    def test_pricing_rule_keeps_its_billing_and_guarantee(self):
        chunk = flat(self.chunk_with("pricing-model", "22% del salario anual bruto").text)
        for condition in ("30% al iniciar la búsqueda", "40% al momento de la contratación", "antes de 6 meses"):
            self.assertIn(condition, chunk)

    def test_training_prices_stay_together_with_the_large_group_rule(self):
        chunk = flat(self.chunk_with("pricing-model", "Programa de 8 semanas: desde 6.200 USD").text)
        self.assertIn("Grupos de más de 15 personas requieren cotización personalizada", chunk)

    def test_sla_times_stay_with_the_statement_that_they_are_averages(self):
        chunk = flat(self.chunk_with("hiring-process-sla", "8 semanas promedio").text)
        self.assertIn("Estos tiempos son promedios", chunk)
        self.assertIn("salvo que el contrato lo especifique explícitamente", chunk)

    def test_each_objection_keeps_its_answer_and_its_condition(self):
        for objection, condition in (
            ("22% me parece caro", "sin aprobación de Marcos Ibáñez"),
            ("¿Puedo pagar todo al final", "debe aprobarlo Finanzas"),
            ("¿Qué pasa si no estoy conforme con la terna", "feedback específico"),
            ("competencia directa", "nunca ocultarlo"),
        ):
            with self.subTest(objection=objection):
                self.assertIn(condition, flat(self.chunk_with("objection-handling", objection).text))

    def test_every_service_line_carries_the_independent_contracting_rule(self):
        for chunk in self.chunks["service-lines"]:
            self.assertIn("Nexova opera tres líneas de negocio", chunk.text)
            self.assertIn("se contrata de forma independiente", flat(chunk.text))


class PurityTests(unittest.TestCase):
    """`data/process` es solo librería estándar y sin E/S (data/process/README.md)."""

    def test_only_standard_library_imports(self):
        tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
        imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        imported |= {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        self.assertTrue(imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names))

    def test_no_file_or_network_access(self):
        tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
        names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        self.assertFalse({"open", "Path", "print", "input"} & names)
        self.assertFalse({"read_text", "write_text", "read_bytes", "write_bytes", "urlopen"} & attributes)


if __name__ == "__main__":
    unittest.main()
