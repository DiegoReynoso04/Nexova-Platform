// Recepción de RFPs (Hito 9, Parte 1): `/rfp/tickets` (services/api/SPECS.md Parte M).
//
// Vocabulario en el frontend (excepción, como en /suppliers y /inventory): la API no lo publica y los
// estados, las sedes y los departamentos necesitan su etiqueta. `tests/rfp-contract.test.mjs` exige
// que coincida con packages/shared/nexova_shared/rfp/vocabulary.py.

export const TICKET_STATUSES = ['analizando', 'descartado', 'analisis_completo'] as const;
export type TicketStatus = (typeof TICKET_STATUSES)[number];

/** Estado técnico, aparte del de negocio. `null` en la API cuando el análisis ya terminó. */
export const PIPELINE_STATES = ['queued', 'running', 'failed'] as const;
export type PipelineState = (typeof PIPELINE_STATES)[number];

export const FAILURE_CAUSES = [
  'rate_limited',
  'timeout',
  'llm_unavailable',
  'invalid_agent_output',
  'conversion',
  'empty_document',
  'config',
  'storage',
  'time_limit',
  'stale',
  'internal',
] as const;
export type FailureCause = (typeof FAILURE_CAUSES)[number];

export const DEPARTMENT_IDS = ['seleccion', 'capacitacion', 'soporte'] as const;
export type DepartmentId = (typeof DEPARTMENT_IDS)[number];

export const CLIENT_HQS = ['España', 'Miami'] as const;
export type ClientHq = (typeof CLIENT_HQS)[number];

export const RFP_CURRENCIES = ['EUR', 'USD'] as const;
export type RfpCurrency = (typeof RFP_CURRENCIES)[number];

export interface PipelineStatus {
  state: PipelineState | null;
  attempts: number;
  error_cause: FailureCause | null;
  error_at: string | null;
}

export interface RfpTicketSummary {
  ticket_id: string;
  original_filename: string;
  status: TicketStatus;
  pipeline: PipelineStatus;
  client_name: string | null;
  departments: DepartmentId[];
  created_at: string;
  updated_at: string;
}

export interface RfpClassification {
  is_rfp: boolean;
  confidence: number;
  reason: string;
}

export interface RfpReadability {
  flesch_kincaid_grade: number;
  gunning_fog: number;
  flesch_reading_ease: number;
}

export interface RfpDocument {
  markdown_chars: number;
  markdown_words: number;
  markdown_tokens_estimated: number;
  readability: RfpReadability | null;
  /** Por qué no hay métricas, cuando no las hay. */
  readability_note: string | null;
}

export interface RfpMetadata {
  client_name: string | null;
  client_hq: ClientHq | null;
  currency: RfpCurrency | null;
  services_requested: string[];
  scope: string[];
  deadline: string | null;
  budget_range: string | null;
}

export interface KeyAspect {
  aspect: string;
  label: string;
  value: string;
  /** Ids de los fragmentos de donde sale el dato. */
  source_ids: string[];
}

export interface SourceExcerpt {
  id: string;
  preview: string;
}

export interface RfpDepartmentSection {
  department_id: DepartmentId;
  name: string;
  owner: string;
  key_aspects: KeyAspect[];
  open_questions: string[];
  source_excerpts: SourceExcerpt[];
}

export interface RfpWorkstream {
  department_id: DepartmentId;
  name: string;
  owner: string;
  request: string;
  asks: string[];
}

export interface RfpConflict {
  topic: string;
  description: string;
  values: { source: string; value: string }[];
}

export interface UnmappedRequest {
  request: string;
  reason: string;
}

export interface RfpAnalysisSummary {
  overview: string;
  workstreams: RfpWorkstream[];
  open_questions: string[];
  conflicts: RfpConflict[];
  unmapped_requests: UnmappedRequest[];
}

/** La última corrida del análisis, resumida. */
export interface RfpRun {
  attempt: number;
  duration_ms: number;
  steps: number;
  llm_calls: number;
}

export interface RfpTicketDetail extends RfpTicketSummary {
  rfp_id: string | null;
  classification: RfpClassification | null;
  document: RfpDocument | null;
  metadata: RfpMetadata | null;
  department_sections: RfpDepartmentSection[];
  summary: RfpAnalysisSummary | null;
  last_run: RfpRun | null;
}

/** Por qué falló una petición. La vista elige el texto por el tipo; nunca muestra el `detail` ni el código. */
export type RfpUiError =
  | { kind: 'not_a_pdf' }
  | { kind: 'invalid_pdf' }
  | { kind: 'file_too_large' }
  | { kind: 'not_found' }
  | { kind: 'unavailable' }
  | { kind: 'timeout' }
  | { kind: 'network' }
  | { kind: 'server_error' }
  | { kind: 'unexpected_response' }
  | { kind: 'config' }
  | { kind: 'session_expired' };
