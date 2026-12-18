// lib/rfp-format.ts: etiquetas de estado, cuándo volver a preguntar y textos de /rfp.

import {
  ACTIVE_POLL_MS,
  FAILED_POLL_MS,
  failureCopy,
  formatPercent,
  formatSeconds,
  nextPollMs,
  readabilityRows,
  rfpErrorCopy,
  statusCopy,
} from '@/lib/rfp-format';
import { FAILURE_CAUSES, type PipelineStatus, type RfpUiError } from '@/types/rfp';

const ERROR_KINDS: RfpUiError['kind'][] = [
  'not_a_pdf', 'invalid_pdf', 'file_too_large', 'not_found', 'unavailable', 'timeout', 'network', 'server_error',
  'unexpected_response', 'config', 'session_expired',
];
// Nada de códigos, causas internas, variables ni direcciones en pantalla.
const TECHNICAL = /\b[45]\d\d\b|https?:|[a-z]+_[a-z]+|[A-Z]{3,}_|\bLLM\b|\bnull\b/;

function pipeline(overrides: Partial<PipelineStatus> = {}): PipelineStatus {
  return { state: null, attempts: 1, error_cause: null, error_at: null, ...overrides };
}

describe('estado de un ticket', () => {
  it('separa el descarte del fallo técnico', () => {
    expect(statusCopy('descartado', pipeline())).toEqual({ label: 'Descartado', tone: 'neutral' });
    expect(statusCopy('analizando', pipeline({ state: 'failed', error_cause: 'timeout' }))).toEqual({
      label: 'Error en el análisis',
      tone: 'danger',
    });
  });

  it('distingue la cola, el análisis y la espera de un reintento', () => {
    expect(statusCopy('analizando', pipeline({ state: 'queued' })).label).toBe('En cola');
    expect(statusCopy('analizando', pipeline({ state: 'running' })).label).toBe('Analizando');
    expect(statusCopy('analizando', pipeline({ state: 'queued', error_cause: 'rate_limited' })).label).toBe('En cola para reintentar');
    expect(statusCopy('analisis_completo', pipeline()).label).toBe('Análisis completo');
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
