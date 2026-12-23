// lib/rfp-format.ts: etiquetas de estado, cuándo volver a preguntar y textos de /rfp.

import {
  ACTIVE_POLL_MS,
  FAILED_POLL_MS,
  evaluationRows,
  failureCopy,
  formatPercent,
  formatSeconds,
  iterationCopy,
  nextPollMs,
  readabilityRows,
  reviewReasons,
  rfpErrorCopy,
  sectionCopy,
  statusCopy,
  type TicketProgress,
} from '@/lib/rfp-format';
import {
  FAILURE_CAUSES,
  SECTION_STATUSES,
  type PipelineStatus,
  type ResponseHandoffStatus,
  type RfpUiError,
  type SectionEvaluation,
  type TicketStatus,
} from '@/types/rfp';

const ERROR_KINDS: RfpUiError['kind'][] = [
  'not_a_pdf', 'invalid_pdf', 'file_too_large', 'not_found', 'unavailable', 'timeout', 'network', 'server_error',
  'unexpected_response', 'config', 'session_expired',
];
// Nada de códigos, causas internas, variables ni direcciones en pantalla.
const TECHNICAL = /\b[45]\d\d\b|https?:|[a-z]+_[a-z]+|[A-Z]{3,}_|\bLLM\b|\bnull\b/;

function pipeline(overrides: Partial<PipelineStatus> = {}): PipelineStatus {
  return { state: null, attempts: 1, error_cause: null, error_at: null, ...overrides };
}

function ticket(status: TicketStatus, state: Partial<PipelineStatus> = {}, handoff: ResponseHandoffStatus | null = null): TicketProgress {
  return { status, pipeline: pipeline(state), handoff_p3_status: handoff };
}

describe('estado de un ticket', () => {
  it('separa el descarte del fallo técnico', () => {
    expect(statusCopy(ticket('descartado', {}))).toEqual({ label: 'Descartado', tone: 'neutral' });
    expect(statusCopy(ticket('analizando', { state: 'failed', error_cause: 'timeout' }))).toEqual({
      label: 'Error en el análisis',
      tone: 'danger',
    });
  });

  it('distingue la cola, el análisis y la espera de un reintento', () => {
    expect(statusCopy(ticket('analizando', { state: 'queued' })).label).toBe('En cola');
    expect(statusCopy(ticket('analizando', { state: 'running' })).label).toBe('Analizando');
    expect(statusCopy(ticket('analizando', { state: 'queued', error_cause: 'rate_limited' })).label).toBe('En cola para reintentar');
    expect(statusCopy(ticket('analisis_completo', {})).label).toBe('Análisis completo');
  });
});

describe('estado de la respuesta', () => {
  it('avanza hasta la evaluación completa', () => {
    expect(statusCopy(ticket('analisis_completo', { state: 'queued' })).label).toBe('Análisis completo');
    expect(statusCopy(ticket('generando_borrador', { state: 'running' }))).toEqual({ label: 'Generando borradores', tone: 'info' });
    expect(statusCopy(ticket('en_evaluacion', { state: 'running' }))).toEqual({ label: 'En evaluación', tone: 'info' });
    expect(statusCopy(ticket('en_evaluacion', {}, 'ready'))).toEqual({ label: 'Evaluación completa', tone: 'success' });
    expect(statusCopy(ticket('needs_human_review', {}, 'ready'))).toEqual({ label: 'Necesita revisión humana', tone: 'warning' });
  });

  it('un fallo a mitad es un error de la respuesta, no del análisis', () => {
    for (const status of ['analisis_completo', 'generando_borrador', 'en_evaluacion'] as const) {
      expect(statusCopy(ticket(status, { state: 'failed', error_cause: 'timeout' }))).toEqual({ label: 'Error en la respuesta', tone: 'danger' });
    }
  });

  it('cada sección dice en qué está y por qué vuelta va', () => {
    expect(SECTION_STATUSES.map((status) => sectionCopy(status).label)).toEqual([
      'Escribiendo', 'En evaluación', 'Aprobado por los evaluadores', 'Necesita revisión humana',
    ]);
    expect(iterationCopy({ iteration: 2, max_iterations: 3 })).toBe('Iteración 2 de 3');
  });
});

describe('evaluación de un borrador', () => {
  const passed: SectionEvaluation = {
    readability: { pass: true, score: 71.2, details: 'Fernández Huerta 71,2.' },
    relevance: { pass: true, missing_aspects: [] },
    compliance: { pass: true, rule_ids: [], violations: [] },
    overall_pass: true,
  };
  const failed: SectionEvaluation = {
    readability: { pass: false, score: 31, details: 'Divide las frases largas.' },
    relevance: { pass: false, missing_aspects: ['Turnos: noches'] },
    compliance: { pass: false, rule_ids: ['support-sla-24h', 'regla-nueva'], violations: ['Falta el SLA de respuesta de 24 horas.'] },
    overall_pass: false,
  };

  it('dice qué pasa y qué no', () => {
    expect(evaluationRows(passed).map((row) => [row.label, row.pass, row.problems])).toEqual([
      ['Cumplimiento', true, []], ['Pertinencia', true, []], ['Legibilidad', true, []],
    ]);
    const [compliance, relevance] = evaluationRows(failed);
    expect(compliance.detail).toBe('No cumple: SLA de respuesta de 24 horas; Otra regla de negocio.');
    expect(compliance.problems).toEqual(['Falta el SLA de respuesta de 24 horas.']);
    expect(relevance.problems).toEqual(['Turnos: noches']);
  });

  it('una revisión humana lleva su motivo', () => {
    expect(reviewReasons(passed)).toEqual([]);
    expect(reviewReasons(failed)).toEqual([
      'Falta el SLA de respuesta de 24 horas.', 'No trata «Turnos: noches».', 'Legibilidad: Divide las frases largas.',
    ]);
  });
});

describe('cuándo volver a preguntar', () => {
  const done = { status: 'analisis_completo' as const, pipeline: pipeline() };
  const running = { status: 'analizando' as const, pipeline: pipeline({ state: 'running' }) };
  const failed = { status: 'analizando' as const, pipeline: pipeline({ state: 'failed' }) };

  it('depende de lo que quede por terminar', () => {
    expect(nextPollMs([])).toBeNull();
    expect(nextPollMs([done])).toBeNull();
    expect(nextPollMs([done, failed])).toBe(FAILED_POLL_MS);
    expect(nextPollMs([failed, running])).toBe(ACTIVE_POLL_MS);
  });

  it('entre el análisis y la respuesta sigue preguntando', () => {
    expect(nextPollMs([ticket('analisis_completo', { state: 'queued' })])).toBe(ACTIVE_POLL_MS);
    expect(nextPollMs([ticket('en_evaluacion', { state: 'running' })])).toBe(ACTIVE_POLL_MS);
    expect(nextPollMs([ticket('en_evaluacion', {}, 'ready'), ticket('needs_human_review', {}, 'ready')])).toBeNull();
  });
});

describe('textos', () => {
  it.each(ERROR_KINDS)('el error %s se explica sin detalles técnicos', (kind) => {
    const copy = rfpErrorCopy({ kind });
    expect(copy.title).not.toBe('');
    expect(`${copy.title} ${copy.body}`).not.toMatch(TECHNICAL);
  });

  it.each([...FAILURE_CAUSES])('la causa %s se explica sin detalles técnicos', (cause) => {
    expect(failureCopy(cause)).toMatch(/\.$/);
    expect(failureCopy(cause)).not.toMatch(TECHNICAL);
  });

  it('sin causa conocida usa el texto general', () => {
    expect(failureCopy(null)).toBe(failureCopy('internal'));
  });

  it('números en español', () => {
    expect(formatPercent(0.987)).toBe('99 %');
    expect(formatSeconds(22_340)).toBe('22,3 s');
    expect(readabilityRows({ flesch_kincaid_grade: 13.19, gunning_fog: 12.18, flesch_reading_ease: 28.09 }).map((row) => row.value)).toEqual([
      '13,2', '12,2', '28,1',
    ]);
  });
});
