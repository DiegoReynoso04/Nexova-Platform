// Recepción y respuesta de RFPs (Hito 9): `/rfp/tickets` (services/api/SPECS.md Partes M y N).
//
// Vocabulario en el frontend (excepción, como en /suppliers y /inventory): la API no lo publica y los
// estados, las sedes y los departamentos necesitan su etiqueta. `tests/rfp-contract.test.mjs` exige
// que coincida con packages/shared/nexova_shared/rfp/vocabulary.py.

export const TICKET_STATUSES = [
  'analizando',
  'descartado',
  'analisis_completo',
  'generando_borrador',
  'en_evaluacion',
  'needs_human_review',
] as const;
export type TicketStatus = (typeof TICKET_STATUSES)[number];

/** Estado de la sección de un departamento en el ciclo generador-evaluador. */
export const SECTION_STATUSES = ['generating', 'evaluating', 'passed', 'needs_human_review'] as const;
export type SectionStatus = (typeof SECTION_STATUSES)[number];

/** `ready`: todas las secciones han terminado su evaluación. */
export const RESPONSE_HANDOFF_STATUSES = ['ready', 'consumed'] as const;
export type ResponseHandoffStatus = (typeof RESPONSE_HANDOFF_STATUSES)[number];

/** Estado técnico, aparte del de negocio. `null` en la API cuando no hay ningún proceso trabajando en el ticket. */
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
  handoff_p3_status: ResponseHandoffStatus | null;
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

/** Lo que dijeron los tres evaluadores de un borrador. */
export interface SectionEvaluation {
  readability: { pass: boolean; score: number | null; details: string };
  relevance: { pass: boolean; missing_aspects: string[] };
  compliance: { pass: boolean; rule_ids: string[]; violations: string[] };
  overall_pass: boolean;
}

export interface SectionDraft {
  section_status: SectionStatus;
  iteration: number;
  max_iterations: number;
  /** Texto plano. `null` mientras se escribe el primero. */
  content: string | null;
  /** La del borrador que se ve; `null` mientras se evalúa. */
  evaluation: SectionEvaluation | null;
}

export interface RfpDepartmentSection {
  department_id: DepartmentId;
  name: string;
  owner: string;
  key_aspects: KeyAspect[];
  open_questions: string[];
  source_excerpts: SourceExcerpt[];
  /** `null` hasta que se empieza a escribir. */
  draft: SectionDraft | null;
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

/** La última corrida del análisis o de la respuesta, resumida. */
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
  last_response_run: RfpRun | null;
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
