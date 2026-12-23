// Presentación de /rfp: etiquetas, textos de error y cuándo volver a preguntar.
// Sin HTTP ni React: lo prueba Jest (__tests__/utils/rfp-format.test.ts).

import type {
  DepartmentId,
  FailureCause,
  RfpReadability,
  RfpTicketSummary,
  RfpUiError,
  SectionDraft,
  SectionEvaluation,
  SectionStatus,
} from '@/types/rfp';

/** Mientras hay un análisis o una respuesta en la cola o en curso. */
export const ACTIVE_POLL_MS = 3_000;
/** Un ticket cuyo proceso falló conserva su estado: solo cambia si alguien lo repite. */
export const FAILED_POLL_MS = 15_000;

/** Nombres del BRIEFING §2.1 (`tests/rfp-contract.test.mjs`). */
export const DEPARTMENT_NAMES: Readonly<Record<DepartmentId, string>> = {
  seleccion: 'Talent Selection Operations',
  capacitacion: 'Corporate Training',
  soporte: 'Customer Support (outsourcing)',
};

export type StatusTone = 'info' | 'success' | 'neutral' | 'warning' | 'danger';

export interface StatusCopy {
  label: string;
  tone: StatusTone;
}

export type TicketProgress = Pick<RfpTicketSummary, 'status' | 'pipeline' | 'handoff_p3_status'>;

/** Un fallo técnico nunca se confunde con un estado de negocio: tiene su propia etiqueta. */
export function statusCopy({ status, pipeline, handoff_p3_status: handoff }: TicketProgress): StatusCopy {
  if (pipeline.state === 'failed') {
    return { label: status === 'analizando' ? 'Error en el análisis' : 'Error en la respuesta', tone: 'danger' };
  }
  switch (status) {
    case 'analizando':
      if (pipeline.state === 'running') return { label: 'Analizando', tone: 'info' };
      return { label: pipeline.error_cause === null ? 'En cola' : 'En cola para reintentar', tone: 'info' };
    case 'descartado':
      return { label: 'Descartado', tone: 'neutral' };
    case 'analisis_completo':
      return { label: 'Análisis completo', tone: 'success' };
    case 'generando_borrador':
      return { label: 'Generando borradores', tone: 'info' };
    case 'en_evaluacion':
      // El ticket no cambia de estado cuando todo pasa: lo dice el paso a la Parte 3.
      return handoff === null ? { label: 'En evaluación', tone: 'info' } : { label: 'Evaluación completa', tone: 'success' };
    case 'needs_human_review':
      return { label: 'Necesita revisión humana', tone: 'warning' };
  }
}

const SECTION_COPY: Readonly<Record<SectionStatus, StatusCopy>> = {
  generating: { label: 'Escribiendo', tone: 'info' },
  evaluating: { label: 'En evaluación', tone: 'info' },
  passed: { label: 'Aprobado por los evaluadores', tone: 'success' },
  needs_human_review: { label: 'Necesita revisión humana', tone: 'warning' },
};

export function sectionCopy(status: SectionStatus): StatusCopy {
  return SECTION_COPY[status];
}

export function iterationCopy(draft: Pick<SectionDraft, 'iteration' | 'max_iterations'>): string {
  return `Iteración ${draft.iteration} de ${draft.max_iterations}`;
}

/** Las reglas del BRIEFING §5 que comprueba el evaluador de cumplimiento (`tests/rfp-contract.test.mjs`). */
export const RULE_LABELS: Readonly<Record<string, string>> = {
  'guarantee-90-days': 'Garantía de satisfacción de 90 días',
  'currency-by-hq': 'Moneda de la sede del cliente',
  'executive-search-min-15-days': 'Cierre no inferior a 15 días',
  'support-sla-24h': 'SLA de respuesta de 24 horas',
  'no-client-names': 'Sin nombres de otros clientes',
  'no-invented-figures': 'Solo cifras con una fuente',
};

export interface CheckRow {
  label: string;
  pass: boolean;
  /** Una línea cuando pasa o cuando el detalle es solo uno. */
  detail: string;
  problems: string[];
}

/** Lo que dijo cada evaluador, en el orden en que se lee mejor. */
export function evaluationRows({ readability, relevance, compliance }: SectionEvaluation): CheckRow[] {
  const broken = compliance.rule_ids.map((id) => RULE_LABELS[id] ?? 'Otra regla de negocio');
  return [
    {
      label: 'Cumplimiento',
      pass: compliance.pass,
      detail: compliance.pass ? 'Respeta las reglas de negocio de Nexova.' : `No cumple: ${broken.join('; ')}.`,
      problems: compliance.violations,
    },
    {
      label: 'Pertinencia',
      pass: relevance.pass,
      detail: relevance.pass ? 'Trata todo lo que pide el cliente.' : 'Falta por tratar:',
      problems: relevance.missing_aspects,
    },
    { label: 'Legibilidad', pass: readability.pass, detail: readability.details, problems: [] },
  ];
}

/** Por qué un borrador agotado necesita a una persona. */
export function reviewReasons(evaluation: SectionEvaluation): string[] {
  return [
    ...evaluation.compliance.violations,
    ...evaluation.relevance.missing_aspects.map((aspect) => `No trata «${aspect}».`),
    ...(evaluation.readability.pass ? [] : [`Legibilidad: ${evaluation.readability.details}`]),
  ];
}

type Pollable = Pick<RfpTicketSummary, 'pipeline'>;

/** Cuánto esperar para volver a preguntar, o `null` si nada va a cambiar. */
export function nextPollMs(tickets: readonly Pollable[]): number | null {
  const open = tickets.filter((ticket) => ticket.pipeline.state !== null);
  if (open.length === 0) return null;
  return open.some((ticket) => ticket.pipeline.state !== 'failed') ? ACTIVE_POLL_MS : FAILED_POLL_MS;
}

const FAILURE_COPY: Readonly<Record<FailureCause, string>> = {
  rate_limited: 'El asistente estaba recibiendo demasiadas consultas.',
  timeout: 'El asistente no respondió a tiempo.',
  llm_unavailable: 'El asistente no estaba disponible.',
  invalid_agent_output: 'El asistente devolvió una respuesta que no se puede usar.',
  conversion: 'No se pudo leer el PDF: puede estar dañado o protegido.',
  empty_document: 'El PDF no tiene texto (por ejemplo, es un documento escaneado). Pide al cliente una versión con texto.',
  config: 'El asistente no está bien configurado.',
  storage: 'No se pudo leer o guardar la información.',
  time_limit: 'El proceso tardó demasiado.',
  stale: 'El proceso se interrumpió a medias.',
  internal: 'Ocurrió un error inesperado.',
};

export function failureCopy(failure: FailureCause | null): string {
  return FAILURE_COPY[failure ?? 'internal'];
}

export interface ErrorCopy {
  title: string;
  body: string;
}

/** Textos por tipo de error. Sin códigos HTTP, URLs ni nombres de variables. */
export function rfpErrorCopy(error: RfpUiError): ErrorCopy {
  switch (error.kind) {
    case 'not_a_pdf':
      return { title: 'Solo se admiten archivos PDF', body: 'Elige el PDF de la solicitud de propuesta.' };
    case 'invalid_pdf':
      return { title: 'El archivo no es un PDF válido', body: 'Comprueba que se abre correctamente y vuelve a subirlo.' };
    case 'file_too_large':
      return { title: 'El archivo es demasiado grande', body: 'El tamaño máximo es de 1 MB aproximadamente.' };
    case 'not_found':
      return { title: 'Esta solicitud no existe', body: 'Vuelve al listado para ver las solicitudes recibidas.' };
    case 'unavailable':
    case 'server_error':
      return { title: 'La recepción de RFPs no está disponible', body: 'Vuelve a intentarlo en unos minutos.' };
    case 'timeout':
      return { title: 'La respuesta está tardando demasiado', body: 'Vuelve a intentarlo en unos segundos.' };
    case 'network':
      return { title: 'No se ha podido conectar', body: 'Comprueba la conexión y vuelve a intentarlo.' };
    case 'config':
      return { title: 'La aplicación no está configurada', body: 'Avisa al equipo técnico.' };
    case 'session_expired':
      return { title: 'La sesión ha caducado', body: 'Inicia sesión de nuevo para continuar.' };
    case 'unexpected_response':
      return { title: 'Respuesta inesperada', body: 'Los datos recibidos no tienen el formato esperado. Inténtalo de nuevo.' };
  }
}

const DECIMALS = new Intl.NumberFormat('es-ES', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const INTEGERS = new Intl.NumberFormat('es-ES');

export function formatCount(value: number): string {
  return INTEGERS.format(value);
}

export function formatPercent(ratio: number): string {
  return `${Math.round(ratio * 100)} %`;
}

export function formatSeconds(milliseconds: number): string {
  return `${DECIMALS.format(milliseconds / 1000)} s`;
}

export function formatDateTime(iso: string, timeZone?: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat('es-ES', { dateStyle: 'medium', timeStyle: 'short', timeZone }).format(date);
}

export interface ReadabilityRow {
  label: string;
  value: string;
  help: string;
}

/** Las fórmulas están pensadas para textos en inglés: orientan, no puntúan al cliente. */
export function readabilityRows(readability: RfpReadability): ReadabilityRow[] {
  return [
    {
      label: 'Flesch-Kincaid',
      value: DECIMALS.format(readability.flesch_kincaid_grade),
      help: 'Años de estudio necesarios para leerlo.',
    },
    { label: 'Gunning Fog', value: DECIMALS.format(readability.gunning_fog), help: 'Más alto, más complejo.' },
    { label: 'Flesch', value: DECIMALS.format(readability.flesch_reading_ease), help: 'De 0 (difícil) a 100 (fácil).' },
  ];
}
