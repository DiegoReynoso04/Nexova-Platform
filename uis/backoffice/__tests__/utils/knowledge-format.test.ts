// lib/knowledge-format.ts: límites de la pregunta, estado de carga y textos de error de /knowledge.

import {
  KNOWLEDGE_TIMEOUT_MS,
  QUESTION_MAX_LENGTH,
  SLOW_ANSWER_AFTER_SECONDS,
  isQuestionTooLong,
  isQuestionValid,
  knowledgeErrorCopy,
  loadingCopy,
  questionLength,
} from '@/lib/knowledge-format';
import type { KnowledgeUiError } from '@/types/knowledge';

const ALL_ERRORS: KnowledgeUiError['kind'][] = [
  'not_configured',
  'rate_limited',
  'assistant_timeout',
  'unavailable',
  'generation_failed',
  'question_invalid',
  'timeout',
  'network',
  'server_error',
  'unexpected_response',
  'config',
  'session_expired',
];

describe('límites de la pregunta', () => {
  it('el máximo es el de la API (SPECS §59)', () => {
    expect(QUESTION_MAX_LENGTH).toBe(500);
  });

  it('cuenta sin los espacios de los extremos, como la API', () => {
    expect(questionLength('  ¿Cuánto cuesta?\n')).toBe(15);
    expect(isQuestionValid('   ')).toBe(false);
    expect(isQuestionValid('¿Cuánto cuesta?')).toBe(true);
    expect(isQuestionValid(` ${'a'.repeat(QUESTION_MAX_LENGTH)} `)).toBe(true);
    expect(isQuestionValid('a'.repeat(QUESTION_MAX_LENGTH + 1))).toBe(false);
    expect(isQuestionTooLong('a'.repeat(QUESTION_MAX_LENGTH + 1))).toBe(true);
    expect(isQuestionTooLong('')).toBe(false);
  });
});

describe('estado de carga', () => {
  it('el timeout de la UI está por encima del peor caso de la API (≈ 23 s)', () => {
    expect(KNOWLEDGE_TIMEOUT_MS).toBeGreaterThanOrEqual(25_000);
  });

  it('muestra los segundos y, pasado un rato, explica la espera', () => {
    expect(loadingCopy(0)).toEqual(expect.objectContaining({ elapsed: '0 s', hint: null }));
    expect(loadingCopy(SLOW_ANSWER_AFTER_SECONDS - 1).hint).toBeNull();
    const slow = loadingCopy(SLOW_ANSWER_AFTER_SECONDS + 0.7);
    expect(slow.elapsed).toBe(`${SLOW_ANSWER_AFTER_SECONDS} s`);
    expect(slow.hint).toMatch(/30 segundos/);
    expect(slow.hint).toMatch(/cancelar/);
  });

  it('el título no cambia con los segundos (lo anuncia el lector de pantalla una vez)', () => {
    expect(loadingCopy(1).title).toBe(loadingCopy(20).title);
    expect(loadingCopy(-3).elapsed).toBe('0 s');
  });
});

describe('knowledgeErrorCopy', () => {
  it('tiene título y texto para cada error, sin detalles técnicos', () => {
    for (const kind of ALL_ERRORS) {
      const copy = knowledgeErrorCopy({ kind } as KnowledgeUiError);
      expect(copy.title.length).toBeGreaterThan(0);
      expect(copy.body.length).toBeGreaterThan(0);
      const text = `${copy.title} ${copy.body}`;
      expect(text).not.toMatch(/\b[45]\d\d\b(?! caracteres)|knowledge_|NEXT_PUBLIC|http|qdrant|openai|modelo|LLM|embedding|services\/api/i);
    }
  });

  it('distingue esperar un minuto, reintentar y avisar al equipo técnico', () => {
    expect(knowledgeErrorCopy({ kind: 'rate_limited' }).body).toMatch(/minuto/);
    expect(knowledgeErrorCopy({ kind: 'not_configured' }).body).toMatch(/equipo técnico/);
    expect(knowledgeErrorCopy({ kind: 'config' })).toEqual(knowledgeErrorCopy({ kind: 'not_configured' }));
    expect(knowledgeErrorCopy({ kind: 'assistant_timeout' })).toEqual(knowledgeErrorCopy({ kind: 'timeout' }));
    expect(knowledgeErrorCopy({ kind: 'question_invalid' }).body).toContain(String(QUESTION_MAX_LENGTH));
  });
});
