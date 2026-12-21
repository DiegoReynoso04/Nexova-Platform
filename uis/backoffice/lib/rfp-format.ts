// Presentación de /rfp: etiquetas, textos de error y cuándo volver a preguntar.
// Sin HTTP ni React: lo prueba Jest (__tests__/utils/rfp-format.test.ts).

import type {
  DepartmentId,
  FailureCause,
  PipelineStatus,
  RfpReadability,
  RfpTicketSummary,
  RfpUiError,
  TicketStatus,
} from '@/types/rfp';

/** Mientras hay un análisis en la cola o en curso. */
export const ACTIVE_POLL_MS = 3_000;
/** Un ticket cuyo análisis falló sigue en `analizando`: solo cambia si alguien lo reprocesa. */
export const FAILED_POLL_MS = 15_000;

/** Nombres del BRIEFING §2.1 (`tests/rfp-contract.test.mjs`). */
export const DEPARTMENT_NAMES: Readonly<Record<DepartmentId, string>> = {
  seleccion: 'Talent Selection Operations',
  capacitacion: 'Corporate Training',
  soporte: 'Customer Support (outsourcing)',
};

export type StatusTone = 'info' | 'success' | 'neutral' | 'danger';

export interface StatusCopy {
  label: string;
  tone: StatusTone;
}

const FINISHED_COPY: Readonly<Record<Exclude<TicketStatus, 'analizando'>, StatusCopy>> = {
  analisis_completo: { label: 'Análisis completo', tone: 'success' },
  descartado: { label: 'Descartado', tone: 'neutral' },
};

/** Un fallo técnico nunca se confunde con un descarte: tiene su propia etiqueta. */
export function statusCopy(status: TicketStatus, pipeline: PipelineStatus): StatusCopy {
  if (status !== 'analizando') return FINISHED_COPY[status];
  if (pipeline.state === 'failed') return { label: 'Error en el análisis', tone: 'danger' };
  if (pipeline.state === 'running') return { label: 'Analizando', tone: 'info' };
  return { label: pipeline.error_cause === null ? 'En cola' : 'En cola para reintentar', tone: 'info' };
}

type Pollable = Pick<RfpTicketSummary, 'status' | 'pipeline'>;

/** Cuánto esperar para volver a preguntar, o `null` si nada va a cambiar. */
export function nextPollMs(tickets: readonly Pollable[]): number | null {
  const open = tickets.filter((ticket) => ticket.status === 'analizando');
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
  time_limit: 'El análisis tardó demasiado.',
  stale: 'El análisis se interrumpió a medias.',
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
