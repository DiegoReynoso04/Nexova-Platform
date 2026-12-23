// Normalizadores: ÚNICA frontera del backoffice donde se acepta `unknown`
// procedente de la red (CLAUDE.md, "Frontera de confianza").
//
// - Validan la FORMA del contrato de services/api/SPECS.md (tipos y número
//   de entradas), no las reglas de negocio del CSV: eso es del backend.
//   Para proveedores (SPECS Parte B) además comprueban que país, moneda,
//   categorías y estado sean valores del vocabulario conocido: la UI los usa
//   para badges y filtros, y un valor desconocido indicaría un contrato roto.
//   Igual para el gestor de incidencias (SPECS Parte E): estados, orígenes,
//   categorías y sedes deben ser valores del CONTEXT, y el resumen debe traer
//   todas las claves de cada enumerado. Y para el inventario (SPECS Parte F):
//   categorías, oficinas, tipos de salida y el `type` de cada orden.
// - Construyen objetos nuevos campo a campo (whitelist). Nunca se hace spread
//   del objeto recibido, así que ninguna propiedad desconocida (p. ej. un
//   `customer_email` que la API enviase por error) llega al estado de la UI.
// - Los errores solo citan la ruta del campo y el tipo esperado/recibido,
//   nunca valores recibidos: no pueden contener PII.
//
// Los tests lo cargan con `node --test` (el alias `@/` lo resuelve
// tests/support/resolve-alias.mjs).

import {
  CURRENCY_BY_OFFICE,
  REPORT_CURRENCIES,
  REPORT_OFFICES,
  RUN_STATUSES,
  type PipelineRun,
  type WeeklyPerformance,
  type WeeklyPerformanceEntry,
} from '@/types/reporting';
import {
  USER_ROLES,
  type AccessToken,
  type AuthField,
  type AuthFieldError,
  type CurrentUser,
  type Profile,
} from '@/types/auth';
import type {
  AnalysisResult,
  ApiErrorBody,
  DistributionItem,
  ExportInfo,
  RuleBreakdownItem,
  SatisfactionDistributionItem,
  SatisfactionResult,
  Totals,
} from '@/types/incidents';
import {
  ERROR_CLASSES,
  TASK_STATUSES,
  type AuthFailureRateRow,
  type DominantEventTypeRow,
  type ErrorRateRow,
  type EventsPerDayRow,
  type PageLoadLatencyRow,
  type TelemetryReport,
  type TelemetryReportTask,
} from '@/types/telemetry-report';
import {
  INCIDENT_BRANCHES,
  INCIDENT_CATEGORIES,
  INCIDENT_ORIGINS,
  INCIDENT_STATUSES,
  type CountItem,
  type Incident,
  type IncidentApiError,
  type IncidentListItem,
  type IncidentSummary,
} from '@/types/incident-manager';
import {
  ASSET_CATEGORIES,
  CURRENCIES,
  EXIT_TYPES,
  OFFICES,
  ORDER_TYPES,
  type Asset,
  type AssetSummary,
  type CostVariance,
  type InboundOrder,
  type InboundOrderCreated,
  type InventoryField,
  API_MESSAGE_MAX_LENGTH,
  type InventoryOrder,
  type OutboundOrder,
  type OutboundOrderCreated,
} from '@/types/inventory';

import type { KnowledgeAnswer } from '@/types/knowledge';
import {
  CLIENT_HQS,
  DEPARTMENT_IDS,
  FAILURE_CAUSES,
  PIPELINE_STATES,
  RESPONSE_HANDOFF_STATUSES,
  RFP_CURRENCIES,
  SECTION_STATUSES,
  TICKET_STATUSES,
  type RfpAnalysisSummary,
  type RfpDepartmentSection,
  type RfpDocument,
  type RfpMetadata,
  type RfpRun,
  type RfpTicketDetail,
  type RfpTicketSummary,
  type SectionDraft,
  type SectionEvaluation,
} from '@/types/rfp';

const COST_VARIANCE_DIRECTIONS = ['increase', 'decrease'] as const;
import {
  SUPPLIER_CATEGORIES,
  SUPPLIER_COUNTRIES,
  SUPPLIER_CURRENCIES,
  SUPPLIER_STATUSES,
  type FieldError,
  type Supplier,
  type SupplierCategory,
  type SupplierField,
} from '@/types/suppliers';

// Estructura fija del contrato (SPECS.md §3.1): siempre las 7 reglas, las 5
// categorías, los 3 estados y las puntuaciones 1–5, aunque valgan 0.
const RULE_COUNT = 7;
const CATEGORY_COUNT = 5;
const STATUS_COUNT = 3;
const SCORE_COUNT = 5;

/** La respuesta no tiene la forma del contrato. El mensaje no incluye valores recibidos. */
export class UnexpectedResponseError extends Error {
  readonly path: string;

  constructor(path: string, expected: string, received: string) {
    super(`Unexpected API response at ${path}: expected ${expected}, received ${received}`);
    this.name = 'UnexpectedResponseError';
    this.path = path;
  }
}

// ---------------------------------------------------------------------------
// Guards y lectores. Solo describen tipos, nunca valores.
// ---------------------------------------------------------------------------

type JsonObject = Record<string, unknown>;

function isObject(value: unknown): value is JsonObject {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function describeType(value: unknown): string {
  if (value === null) return 'null';
  if (Array.isArray(value)) return 'array';
  return typeof value;
}

function expectObject(value: unknown, path: string): JsonObject {
  if (!isObject(value)) throw new UnexpectedResponseError(path, 'object', describeType(value));
  return value;
}

function readString(source: JsonObject, key: string, path: string): string {
  const value = source[key];
  if (typeof value !== 'string') throw new UnexpectedResponseError(`${path}.${key}`, 'string', describeType(value));
  return value;
}

function readNullableString(source: JsonObject, key: string, path: string): string | null {
  const value = source[key];
  if (value !== null && typeof value !== 'string') {
    throw new UnexpectedResponseError(`${path}.${key}`, 'string | null', describeType(value));
  }
  return value;
}

/** Conteos y puntuaciones: enteros en el contrato (int en el backend). */
function readInteger(source: JsonObject, key: string, path: string): number {
  const value = source[key];
  if (typeof value !== 'number' || !Number.isInteger(value)) {
    throw new UnexpectedResponseError(`${path}.${key}`, 'integer', describeType(value));
  }
  return value;
}

function readBoolean(source: JsonObject, key: string, path: string): boolean {
  const value = source[key];
  if (typeof value !== 'boolean') throw new UnexpectedResponseError(`${path}.${key}`, 'boolean', describeType(value));
  return value;
}

function readObject(source: JsonObject, key: string, path: string): JsonObject {
  return expectObject(source[key], `${path}.${key}`);
}

function readFixedArray<T>(
  source: JsonObject,
  key: string,
  path: string,
  length: number,
  parseItem: (item: unknown, itemPath: string) => T
): T[] {
  const value = source[key];
  const arrayPath = `${path}.${key}`;
  if (!Array.isArray(value)) throw new UnexpectedResponseError(arrayPath, 'array', describeType(value));
  if (value.length !== length) {
    throw new UnexpectedResponseError(arrayPath, `${length} items`, `${value.length} items`);
  }
  return value.map((item, index) => parseItem(item, `${arrayPath}[${index}]`));
}

// ---------------------------------------------------------------------------
// Piezas del contrato
// ---------------------------------------------------------------------------

function parseTotals(value: JsonObject, path: string): Totals {
  return {
    total_records: readInteger(value, 'total_records', path),
    valid_records: readInteger(value, 'valid_records', path),
    invalid_records: readInteger(value, 'invalid_records', path),
  };
}

function parseRuleItem(item: unknown, path: string): RuleBreakdownItem {
  const value = expectObject(item, path);
  return {
    code: readString(value, 'code', path),
    label: readString(value, 'label', path),
    count: readInteger(value, 'count', path),
  };
}

function parseDistributionItem(item: unknown, path: string): DistributionItem {
  const value = expectObject(item, path);
  return {
    code: readString(value, 'code', path),
    count: readInteger(value, 'count', path),
    percentage: readNullableString(value, 'percentage', path),
  };
}

function parseScoreItem(item: unknown, path: string): SatisfactionDistributionItem {
  const value = expectObject(item, path);
  return {
    score: readInteger(value, 'score', path),
    label: readString(value, 'label', path),
    count: readInteger(value, 'count', path),
  };
}

function parseSatisfaction(value: JsonObject, path: string): SatisfactionResult {
  return {
    closed_tickets: readInteger(value, 'closed_tickets', path),
    scored_tickets: readInteger(value, 'scored_tickets', path),
    average_score: readNullableString(value, 'average_score', path),
    distribution: readFixedArray(value, 'distribution', path, SCORE_COUNT, parseScoreItem),
  };
}

function parseExportInfo(value: JsonObject, path: string): ExportInfo {
  return {
    available: readBoolean(value, 'available', path),
    url: readString(value, 'url', path),
    filename: readString(value, 'filename', path),
    format: readString(value, 'format', path),
  };
}

// ---------------------------------------------------------------------------
// API pública
// ---------------------------------------------------------------------------

/**
 * Respuesta 200 de `POST /api/incidents/analyze` → `AnalysisResult`.
 * Lanza `UnexpectedResponseError` si la forma no coincide con el contrato.
 */
export function normalizeAnalysisResponse(input: unknown): AnalysisResult {
  const root = 'response';
  const body = expectObject(input, root);
  return {
    analysis_id: readString(body, 'analysis_id', root),
    analyzed_at: readString(body, 'analyzed_at', root),
    totals: parseTotals(readObject(body, 'totals', root), `${root}.totals`),
    invalid_breakdown: readFixedArray(body, 'invalid_breakdown', root, RULE_COUNT, parseRuleItem),
    categories: readFixedArray(body, 'categories', root, CATEGORY_COUNT, parseDistributionItem),
    statuses: readFixedArray(body, 'statuses', root, STATUS_COUNT, parseDistributionItem),
    satisfaction: parseSatisfaction(readObject(body, 'satisfaction', root), `${root}.satisfaction`),
    export: parseExportInfo(readObject(body, 'export', root), `${root}.export`),
  };
}

/**
 * Cuerpo de error de la API → `{code, detail}` con solo los campos que sean
 * string. Nunca lanza: ante cualquier forma inesperada devuelve `null` en el
 * campo correspondiente. No copia nada más del cuerpo.
 */
export function normalizeApiErrorBody(input: unknown): ApiErrorBody {
  if (!isObject(input)) return { code: null, detail: null };
  const { code, detail } = input;
  return {
    code: typeof code === 'string' ? code : null,
    detail: typeof detail === 'string' ? detail : null,
  };
}

// ---------------------------------------------------------------------------
// Directorio de proveedores (services/api/SPECS.md Parte B)
// ---------------------------------------------------------------------------

function isOneOf<T extends string>(values: readonly T[], value: unknown): value is T {
  return values.some((candidate) => candidate === value);
}

function readOneOf<T extends string>(source: JsonObject, key: string, path: string, values: readonly T[]): T {
  const value = source[key];
  if (!isOneOf(values, value)) throw new UnexpectedResponseError(`${path}.${key}`, values.join(' | '), describeType(value));
  return value;
}

function readFiniteNumber(source: JsonObject, key: string, path: string): number {
  const value = source[key];
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new UnexpectedResponseError(`${path}.${key}`, 'number', describeType(value));
  }
  return value;
}

function readCategories(source: JsonObject, path: string): SupplierCategory[] {
  const value = source.categories;
  const arrayPath = `${path}.categories`;
  if (!Array.isArray(value)) throw new UnexpectedResponseError(arrayPath, 'array', describeType(value));
  return value.map((item, index) => {
    if (!isOneOf(SUPPLIER_CATEGORIES, item)) {
      throw new UnexpectedResponseError(`${arrayPath}[${index}]`, 'supplier category', describeType(item));
    }
    return item;
  });
}

function parseSupplier(input: unknown, path: string): Supplier {
  const value = expectObject(input, path);
  return {
    id: readInteger(value, 'id', path),
    name: readString(value, 'name', path),
    country: readOneOf(value, 'country', path, SUPPLIER_COUNTRIES),
    categories: readCategories(value, path),
    monthly_rate: readFiniteNumber(value, 'monthly_rate', path),
    currency: readOneOf(value, 'currency', path, SUPPLIER_CURRENCIES),
    updated_at: readString(value, 'updated_at', path),
    status: readOneOf(value, 'status', path, SUPPLIER_STATUSES),
    contract_renewal_date: readNullableString(value, 'contract_renewal_date', path),
    contact_email: readNullableString(value, 'contact_email', path),
    notes: readNullableString(value, 'notes', path),
  };
}

/** Respuesta 200/201 con un proveedor (`GET /suppliers/{id}`, `POST`, `PATCH`). */
export function normalizeSupplier(input: unknown): Supplier {
  return parseSupplier(input, 'response');
}

/** Respuesta 200 de `GET /suppliers`: lista de proveedores. */
export function normalizeSupplierList(input: unknown): Supplier[] {
  if (!Array.isArray(input)) throw new UnexpectedResponseError('response', 'array', describeType(input));
  return input.map((item, index) => parseSupplier(item, `response[${index}]`));
}

const SUPPLIER_FIELDS: readonly SupplierField[] = [
  'name',
  'country',
  'categories',
  'monthly_rate',
  'currency',
  'status',
  'contract_renewal_date',
  'contact_email',
  'notes',
];
// Pydantic antepone este prefijo a los errores de validadores propios.
const PYDANTIC_VALUE_ERROR_PREFIX = 'Value error, ';

/**
 * `detail` de un 422 (`[{loc, msg, type}]`, SPECS §4) → errores por campo.
 * `loc` = ["body", "<campo>", ...]; si el campo no es del formulario (p. ej.
 * un error de todo el body), `field` es `null`. Entradas mal formadas se
 * ignoran. Nunca lanza.
 */
export function normalizeValidationErrors(input: unknown): FieldError[] {
  return collectValidationErrors(input, (location) => (isOneOf(SUPPLIER_FIELDS, location) ? location : null));
}

/**
 * Recorre el `detail` de un 422 y traduce cada `loc` a un campo con `toField`.
 * Entradas mal formadas se ignoran. Nunca lanza.
 */
function collectValidationErrors<F extends string>(
  input: unknown,
  toField: (location: unknown) => F | null
): { field: F | null; message: string }[] {
  if (!isObject(input) || !Array.isArray(input.detail)) return [];
  const errors: { field: F | null; message: string }[] = [];
  for (const item of input.detail) {
    if (!isObject(item) || typeof item.msg !== 'string' || !Array.isArray(item.loc)) continue;
    const location = item.loc[0] === 'body' ? item.loc[1] : undefined;
    const message = item.msg.startsWith(PYDANTIC_VALUE_ERROR_PREFIX)
      ? item.msg.slice(PYDANTIC_VALUE_ERROR_PREFIX.length)
      : item.msg;
    errors.push({ field: toField(location), message });
  }
  return errors;
}

// ---------------------------------------------------------------------------
// Autenticación y cuenta (services/api/SPECS.md Parte C, §17–§18 y §23)
// ---------------------------------------------------------------------------

// Campos que puede nombrar un 422 de la API. `password_confirmation` no: es solo del cliente.
const AUTH_FIELDS: readonly AuthField[] = ['email', 'password', 'name', 'phone', 'address', 'current_password', 'new_password'];

/** Respuesta 200 de `POST /auth/login`. Exige un `access_token` no vacío. */
export function normalizeAccessToken(input: unknown): AccessToken {
  const root = 'response';
  const body = expectObject(input, root);
  const accessToken = readString(body, 'access_token', root);
  if (accessToken.trim() === '') throw new UnexpectedResponseError(`${root}.access_token`, 'non-empty string', 'empty string');
  return {
    access_token: accessToken,
    token_type: readString(body, 'token_type', root),
    expires_in: readInteger(body, 'expires_in', root),
  };
}

function parseProfile(input: unknown, path: string): Profile {
  const value = expectObject(input, path);
  return {
    name: readNullableString(value, 'name', path),
    phone: readNullableString(value, 'phone', path),
    address: readNullableString(value, 'address', path),
  };
}

/** Respuesta 200 de `GET /profiles/me` y `PUT /profiles/me`. */
export function normalizeProfile(input: unknown): Profile {
  return parseProfile(input, 'response');
}

/** Respuesta 200 de `GET /auth/me`. Nunca copia campos fuera del contrato. */
export function normalizeCurrentUser(input: unknown): CurrentUser {
  const root = 'response';
  const body = expectObject(input, root);
  return {
    id: readString(body, 'id', root),
    email: readString(body, 'email', root),
    role: readOneOf(body, 'role', root, USER_ROLES),
    created_at: readString(body, 'created_at', root),
    profile: body.profile === null ? null : parseProfile(body.profile, `${root}.profile`),
  };
}

/**
 * `detail` de un 422 de `/auth/login`, `/users`, `/profiles/me` o de las rutas
 * de contraseña de AUTH-03 → errores por campo. El formulario OAuth2 del login
 * llama `username` al email.
 */
export function normalizeAuthValidationErrors(input: unknown): AuthFieldError[] {
  return collectValidationErrors(input, (location) => {
    if (location === 'username') return 'email';
    return isOneOf(AUTH_FIELDS, location) ? location : null;
  });
}

// ---------------------------------------------------------------------------
// Gestor centralizado de incidencias (services/api/SPECS.md Parte E)
// ---------------------------------------------------------------------------

function parseIncidentListItem(input: unknown, path: string): IncidentListItem {
  const value = expectObject(input, path);
  return {
    id: readString(value, 'id', path),
    title: readString(value, 'title', path),
    description: readString(value, 'description', path),
    category: readOneOf(value, 'category', path, INCIDENT_CATEGORIES),
    status: readOneOf(value, 'status', path, INCIDENT_STATUSES),
    origin: readOneOf(value, 'origin', path, INCIDENT_ORIGINS),
    branch: readOneOf(value, 'branch', path, INCIDENT_BRANCHES),
    created_at: readString(value, 'created_at', path),
  };
}

function parseIncident(input: unknown, path: string): Incident {
  const item = parseIncidentListItem(input, path);
  return { ...item, updated_at: readString(expectObject(input, path), 'updated_at', path) };
}

/** Respuesta 200/201 con una incidencia (`GET /api/incidents/{id}`, `POST`, `PATCH …/status`). */
export function normalizeIncident(input: unknown): Incident {
  return parseIncident(input, 'response');
}

/** Respuesta 200 de `GET /api/incidents`: filas sin `updated_at` (la API ya no lo envía en el listado). */
export function normalizeIncidentList(input: unknown): IncidentListItem[] {
  if (!Array.isArray(input)) throw new UnexpectedResponseError('response', 'array', describeType(input));
  return input.map((item, index) => parseIncidentListItem(item, `response[${index}]`));
}

/**
 * Diccionario de conteos → lista en el orden del vocabulario. Debe traer
 * exactamente una entrada entera por cada valor (la API envía todas, aunque valgan 0).
 */
function readCounts<T extends string>(source: JsonObject, key: string, path: string, values: readonly T[]): CountItem<T>[] {
  const counts = readObject(source, key, path);
  const countsPath = `${path}.${key}`;
  const received = Object.keys(counts).length;
  if (received !== values.length) {
    throw new UnexpectedResponseError(countsPath, `${values.length} keys`, `${received} keys`);
  }
  return values.map((value) => ({ value, count: readInteger(counts, value, countsPath) }));
}

/** Respuesta 200 de `GET /api/incidents/summary`. */
export function normalizeIncidentSummary(input: unknown): IncidentSummary {
  const value = expectObject(input, 'response');
  return {
    total: readInteger(value, 'total', 'response'),
    by_status: readCounts(value, 'by_status', 'response', INCIDENT_STATUSES),
    by_category: readCounts(value, 'by_category', 'response', INCIDENT_CATEGORIES),
    by_origin: readCounts(value, 'by_origin', 'response', INCIDENT_ORIGINS),
    by_branch: readCounts(value, 'by_branch', 'response', INCIDENT_BRANCHES),
  };
}

/**
 * Cuerpo de un 400/404 del gestor: `code` y, de `detail`, solo `field` y
 * `error` de cada elemento. El `message` del servidor se descarta: la UI
 * muestra sus propios textos. Nunca lanza: un cuerpo inesperado da `{code: null, errors: []}`.
 */
export function normalizeIncidentApiError(input: unknown): IncidentApiError {
  if (!isObject(input)) return { code: null, errors: [] };
  const { code, detail } = input;
  const errors = Array.isArray(detail)
    ? detail.flatMap((item) =>
        isObject(item) && typeof item.field === 'string' && typeof item.error === 'string'
          ? [{ field: item.field, error: item.error }]
          : []
      )
    : [];
  return { code: typeof code === 'string' ? code : null, errors };
}

// ---------------------------------------------------------------------------
// Inventario (services/api/SPECS.md Parte F, §37–§38)
// ---------------------------------------------------------------------------

function parseAsset(input: unknown, path: string): Asset {
  const value = expectObject(input, path);
  return {
    id: readInteger(value, 'id', path),
    name: readString(value, 'name', path),
    sku: readString(value, 'sku', path),
    category: readOneOf(value, 'category', path, ASSET_CATEGORIES),
    office: readOneOf(value, 'office', path, OFFICES),
    current_stock: readInteger(value, 'current_stock', path),
  };
}

/** Respuesta 200 de `GET /inventory/products/{id}`. */
export function normalizeAsset(input: unknown): Asset {
  return parseAsset(input, 'response');
}

/** Respuesta 200 de `GET /inventory/products`: lista de activos. */
export function normalizeAssetList(input: unknown): Asset[] {
  if (!Array.isArray(input)) throw new UnexpectedResponseError('response', 'array', describeType(input));
  return input.map((item, index) => parseAsset(item, `response[${index}]`));
}

function parseAssetSummary(source: JsonObject, path: string): AssetSummary {
  const value = readObject(source, 'asset', path);
  const assetPath = `${path}.asset`;
  return {
    id: readInteger(value, 'id', assetPath),
    name: readString(value, 'name', assetPath),
    sku: readString(value, 'sku', assetPath),
  };
}

function parseOrder(input: unknown, path: string): InventoryOrder {
  const value = expectObject(input, path);
  const type = readOneOf(value, 'type', path, ORDER_TYPES);
  const common = {
    id: readInteger(value, 'id', path),
    asset: parseAssetSummary(value, path),
    quantity: readInteger(value, 'quantity', path),
    office: readOneOf(value, 'office', path, OFFICES),
    created_at: readString(value, 'created_at', path),
    user_uuid: readString(value, 'user_uuid', path),
  };
  if (type === 'inbound') {
    return {
      type,
      ...common,
      supplier: readString(value, 'supplier', path),
      unit_cost: value.unit_cost === null ? null : readFiniteNumber(value, 'unit_cost', path),
      currency: value.currency === null ? null : readOneOf(value, 'currency', path, CURRENCIES),
    };
  }
  return {
    type,
    ...common,
    exit_type: readOneOf(value, 'exit_type', path, EXIT_TYPES),
    assigned_to: readNullableString(value, 'assigned_to', path),
  };
}

/** Respuesta 201 de `POST /inventory/orders/inbound`. */
export function normalizeInboundOrder(input: unknown): InboundOrder {
  const order = parseOrder(input, 'response');
  if (order.type !== 'inbound') throw new UnexpectedResponseError('response.type', 'inbound', 'outbound');
  return order;
}

/** Respuesta 201 de `POST /inventory/orders/outbound`. */
export function normalizeOutboundOrder(input: unknown): OutboundOrder {
  const order = parseOrder(input, 'response');
  if (order.type !== 'outbound') throw new UnexpectedResponseError('response.type', 'outbound', 'inbound');
  return order;
}

function parseCostVariance(source: JsonObject, path: string): CostVariance | null {
  if (source.cost_variance === null) return null;
  const value = readObject(source, 'cost_variance', path);
  const variancePath = `${path}.cost_variance`;
  return {
    reference_unit_cost: readFiniteNumber(value, 'reference_unit_cost', variancePath),
    variance_pct: readFiniteNumber(value, 'variance_pct', variancePath),
    direction: readOneOf(value, 'direction', variancePath, COST_VARIANCE_DIRECTIONS),
    threshold_pct: readFiniteNumber(value, 'threshold_pct', variancePath),
    reference_window: readInteger(value, 'reference_window', variancePath),
  };
}

/** Respuesta 201 de `POST /inventory/orders/inbound` con los derivados de la telemetría (P9, P10). */
export function normalizeInboundOrderCreated(input: unknown): InboundOrderCreated {
  const order = normalizeInboundOrder(input);
  const body = expectObject(input, 'response');
  return {
    ...order,
    supplier_key: readNullableString(body, 'supplier_key', 'response'),
    cost_variance: parseCostVariance(body, 'response'),
  };
}

/** Respuesta 201 de `POST /inventory/orders/outbound` con el stock que calculó la API. */
export function normalizeOutboundOrderCreated(input: unknown): OutboundOrderCreated {
  const order = normalizeOutboundOrder(input);
  const body = expectObject(input, 'response');
  return {
    ...order,
    stock_before: readInteger(body, 'stock_before', 'response'),
    stock_after: readInteger(body, 'stock_after', 'response'),
    min_stock: readInteger(body, 'min_stock', 'response'),
    currency: readOneOf(body, 'currency', 'response', CURRENCIES),
  };
}

/** Respuesta 200 de `GET /inventory/orders`: entradas y salidas, distinguidas por `type`. */
export function normalizeOrderList(input: unknown): InventoryOrder[] {
  if (!Array.isArray(input)) throw new UnexpectedResponseError('response', 'array', describeType(input));
  return input.map((item, index) => parseOrder(item, `response[${index}]`));
}

const INVENTORY_FIELDS: readonly InventoryField[] = ['asset_id', 'quantity', 'supplier', 'unit_cost', 'exit_type', 'assigned_to', 'office'];

/** Un error de un 422 del inventario tal como lo lee el frontend. */
export interface InventoryValidationIssue {
  /** `null` si `loc` no es un campo del formulario. */
  field: InventoryField | null;
  /** `msg` de la API utilizable (texto plano, sin prefijo, ≤ API_MESSAGE_MAX_LENGTH), o `null`. */
  apiMessage: string | null;
}

/**
 * `detail` de un 422 del inventario → campo y `msg` de cada error. A
 * diferencia de `collectValidationErrors`, un error sin `msg` de texto se
 * conserva (con `apiMessage: null`): su campo sigue siendo útil. El `msg` se
 * descarta si no es texto, está vacío o supera API_MESSAGE_MAX_LENGTH. Nunca lanza.
 */
export function normalizeInventoryValidationErrors(input: unknown): InventoryValidationIssue[] {
  if (!isObject(input) || !Array.isArray(input.detail)) return [];
  const issues: InventoryValidationIssue[] = [];
  for (const item of input.detail) {
    if (!isObject(item) || !Array.isArray(item.loc)) continue;
    const location = item.loc[0] === 'body' ? item.loc[1] : undefined;
    const field = isOneOf(INVENTORY_FIELDS, location) ? location : null;
    let apiMessage: string | null = null;
    if (typeof item.msg === 'string') {
      const text = (item.msg.startsWith(PYDANTIC_VALUE_ERROR_PREFIX) ? item.msg.slice(PYDANTIC_VALUE_ERROR_PREFIX.length) : item.msg).trim();
      if (text !== '' && text.length <= API_MESSAGE_MAX_LENGTH) apiMessage = text;
    }
    issues.push({ field, apiMessage });
  }
  return issues;
}

// ---------------------------------------------------------------------------
// Telemetría: identidad del envelope desde los claims del JWT (ticket de captura)
// ---------------------------------------------------------------------------

/** UUID v4 en minúsculas: el patrón de `sessionId`/`userId` del envelope (docs/telemetry/event-schemas.json). */
const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

/** `sub` y `sid` del payload del JWT, o `null` si faltan o no son UUID v4. */
export interface TokenIdentity {
  userId: string | null;
  sessionId: string | null;
}

function readUuidClaim(source: JsonObject, key: string): string | null {
  const value = source[key];
  return typeof value === 'string' && UUID_V4.test(value) ? value : null;
}

/**
 * Payload decodificado del JWT → identidad de la telemetría. Nunca lanza: un
 * token ilegible o anterior al claim `sid` da `null` (eventos anónimos o sin
 * sesión). La firma no se comprueba aquí: la API es la autoridad.
 */
export function normalizeTokenIdentity(input: unknown): TokenIdentity {
  if (!isObject(input)) return { userId: null, sessionId: null };
  return { userId: readUuidClaim(input, 'sub'), sessionId: readUuidClaim(input, 'sid') };
}

// ---------------------------------------------------------------------------
// Reporte técnico de telemetría (services/api/SPECS.md §48)
// ---------------------------------------------------------------------------

function readRows<T>(source: JsonObject, key: string, path: string, parseRow: (row: JsonObject, rowPath: string) => T): T[] {
  const value = source[key];
  const arrayPath = `${path}.${key}`;
  if (!Array.isArray(value)) throw new UnexpectedResponseError(arrayPath, 'array', describeType(value));
  return value.map((item, index) => {
    const rowPath = `${arrayPath}[${index}]`;
    return parseRow(expectObject(item, rowPath), rowPath);
  });
}

function eventsPerDayRow(row: JsonObject, path: string): EventsPerDayRow {
  return { day: readString(row, 'day', path), service: readString(row, 'service', path), events: readInteger(row, 'events', path) };
}

function errorRateRow(row: JsonObject, path: string): ErrorRateRow {
  return {
    day: readString(row, 'day', path),
    error_type: readString(row, 'error_type', path),
    error_class: readOneOf(row, 'error_class', path, ERROR_CLASSES),
    errors: readInteger(row, 'errors', path),
    total_events: readInteger(row, 'total_events', path),
    error_rate: readFiniteNumber(row, 'error_rate', path),
  };
}

function pageLoadLatencyRow(row: JsonObject, path: string): PageLoadLatencyRow {
  return {
    day: readString(row, 'day', path),
    route_template: readString(row, 'route_template', path),
    outcome: readString(row, 'outcome', path),
    loads: readInteger(row, 'loads', path),
    avg_ms: readFiniteNumber(row, 'avg_ms', path),
    max_ms: readFiniteNumber(row, 'max_ms', path),
  };
}

function dominantEventTypeRow(row: JsonObject, path: string): DominantEventTypeRow {
  return {
    event_type: readString(row, 'event_type', path),
    service: readString(row, 'service', path),
    events: readInteger(row, 'events', path),
    share: readFiniteNumber(row, 'share', path),
  };
}

function authFailureRateRow(row: JsonObject, path: string): AuthFailureRateRow {
  return {
    day: readString(row, 'day', path),
    failed: readInteger(row, 'failed', path),
    succeeded: readInteger(row, 'succeeded', path),
    attempts: readInteger(row, 'attempts', path),
    failure_rate: readFiniteNumber(row, 'failure_rate', path),
  };
}

export function normalizeTelemetryReport(input: unknown): TelemetryReport {
  const value = expectObject(input, 'response');
  const period = readObject(value, 'period', 'response');
  const metrics = readObject(value, 'metrics', 'response');
  const path = 'response.metrics';
  return {
    period: { from: readString(period, 'from', 'response.period'), to: readString(period, 'to', 'response.period') },
    metrics: {
      events_per_day: readRows(metrics, 'events_per_day', path, eventsPerDayRow),
      error_rate_by_type: readRows(metrics, 'error_rate_by_type', path, errorRateRow),
      page_load_latency_by_route: readRows(metrics, 'page_load_latency_by_route', path, pageLoadLatencyRow),
      dominant_event_types: readRows(metrics, 'dominant_event_types', path, dominantEventTypeRow),
      auth_failure_rate: readRows(metrics, 'auth_failure_rate', path, authFailureRateRow),
    },
  };
}

/** `202 {"task_id"}` de `GET /telemetry/report` (SPECS Parte J, §54): el id de la tarea, un UUID v4. */
export function normalizeTaskAccepted(input: unknown): string {
  const value = expectObject(input, 'response');
  const taskId = readString(value, 'task_id', 'response');
  if (!UUID_V4.test(taskId)) throw new UnexpectedResponseError('response.task_id', 'uuid v4', 'string');
  return taskId;
}

/**
 * `GET /tasks/{task_id}` de una tarea del reporte (SPECS Parte J, §56). Solo se leen el
 * estado y, en `success`, el reporte (con su normalizador). De un `failure` no se lee
 * nada más: la API devuelve un objeto fijo y aquí no hay nada que mostrar de él.
 */
export function normalizeTelemetryReportTask(input: unknown, expectedTaskId: string): TelemetryReportTask {
  const value = expectObject(input, 'response');
  if (readString(value, 'task_id', 'response') !== expectedTaskId) {
    throw new UnexpectedResponseError('response.task_id', 'the requested task id', 'another id');
  }
  const status = readOneOf(value, 'status', 'response', TASK_STATUSES);
  switch (status) {
    case 'success':
      return { status, report: normalizeTelemetryReport(value.result) };
    case 'failure':
      return { status };
    case 'pending':
    case 'started':
      if (value.result !== null) throw new UnexpectedResponseError('response.result', 'null', describeType(value.result));
      return { status };
  }
}

// ---------------------------------------------------------------------------
// Reporte semanal de desempeño (services/api/SPECS.md Parte I; BRIEFING §4 y §6)
// ---------------------------------------------------------------------------

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function readIsoDate(source: JsonObject, key: string, path: string): string {
  const value = readString(source, key, path);
  if (!ISO_DATE.test(value)) throw new UnexpectedResponseError(`${path}.${key}`, 'date YYYY-MM-DD', 'string');
  return value;
}

function weeklyPerformanceEntry(row: JsonObject, path: string): WeeklyPerformanceEntry {
  const office = readOneOf(row, 'office', path, REPORT_OFFICES);
  const currency = readOneOf(row, 'currency', path, REPORT_CURRENCIES);
  // Cada oficina con su moneda: un par incoherente rompe el contrato y nunca se muestra.
  if (currency !== CURRENCY_BY_OFFICE[office]) {
    throw new UnexpectedResponseError(`${path}.currency`, CURRENCY_BY_OFFICE[office], 'another currency');
  }
  return {
    office,
    programme_id: readString(row, 'programme_id', path),
    total_material_cost: readFiniteNumber(row, 'total_material_cost', path),
    kits_delivered_count: readInteger(row, 'kits_delivered_count', path),
    shortage_events_count: readInteger(row, 'shortage_events_count', path),
    cost_variance_events_count: readInteger(row, 'cost_variance_events_count', path),
    currency,
  };
}

export function normalizeWeeklyPerformance(input: unknown): WeeklyPerformance {
  const value = expectObject(input, 'response');
  return {
    week_start: readIsoDate(value, 'week_start', 'response'),
    entries: readRows(value, 'entries', 'response', weeklyPerformanceEntry),
  };
}

/** De la última corrida solo se leen estado, instantes y semanas cubiertas. */
export function normalizePipelineRun(input: unknown): PipelineRun {
  const value = expectObject(input, 'response');
  return {
    status: readOneOf(value, 'status', 'response', RUN_STATUSES),
    started_at: readString(value, 'started_at', 'response'),
    finished_at: readNullableString(value, 'finished_at', 'response'),
    week_from: readIsoDate(value, 'week_from', 'response'),
    week_to: readIsoDate(value, 'week_to', 'response'),
  };
}

// ---------------------------------------------------------------------------
// Base de conocimiento de ventas (services/api/SPECS.md Parte K)
// ---------------------------------------------------------------------------

/** Solo se lee `answer`. Una respuesta vacía nunca se muestra como si fuera una respuesta. */
export function normalizeKnowledgeAnswer(input: unknown): KnowledgeAnswer {
  const value = expectObject(input, 'response');
  const answer = readString(value, 'answer', 'response');
  if (answer.trim() === '') throw new UnexpectedResponseError('response.answer', 'non-empty string', 'empty string');
  return { answer };
}

// ---------------------------------------------------------------------------
// Recepción de RFPs (services/api/SPECS.md Parte M)
// ---------------------------------------------------------------------------

function readNullableOneOf<T extends string>(source: JsonObject, key: string, path: string, values: readonly T[]): T | null {
  return source[key] === null ? null : readOneOf(source, key, path, values);
}

function readNullableObject<T>(source: JsonObject, key: string, path: string, parse: (value: JsonObject, valuePath: string) => T): T | null {
  return source[key] === null ? null : parse(readObject(source, key, path), `${path}.${key}`);
}

function readStrings(source: JsonObject, key: string, path: string): string[] {
  const value = source[key];
  const arrayPath = `${path}.${key}`;
  if (!Array.isArray(value)) throw new UnexpectedResponseError(arrayPath, 'array', describeType(value));
  return value.map((item, index) => {
    if (typeof item !== 'string') throw new UnexpectedResponseError(`${arrayPath}[${index}]`, 'string', describeType(item));
    return item;
  });
}

function readListOf<T extends string>(source: JsonObject, key: string, path: string, values: readonly T[]): T[] {
  return readStrings(source, key, path).map((item, index) => {
    if (!isOneOf(values, item)) throw new UnexpectedResponseError(`${path}.${key}[${index}]`, 'known value', 'another value');
    return item;
  });
}

function parseRfpSummary(value: JsonObject, path: string): RfpTicketSummary {
  const pipeline = readObject(value, 'pipeline', path);
  const pipelinePath = `${path}.pipeline`;
  return {
    ticket_id: readString(value, 'ticket_id', path),
    original_filename: readString(value, 'original_filename', path),
    status: readOneOf(value, 'status', path, TICKET_STATUSES),
    pipeline: {
      state: readNullableOneOf(pipeline, 'state', pipelinePath, PIPELINE_STATES),
      attempts: readInteger(pipeline, 'attempts', pipelinePath),
      error_cause: readNullableOneOf(pipeline, 'error_cause', pipelinePath, FAILURE_CAUSES),
      error_at: readNullableString(pipeline, 'error_at', pipelinePath),
    },
    client_name: readNullableString(value, 'client_name', path),
    departments: readListOf(value, 'departments', path, DEPARTMENT_IDS),
    handoff_p3_status: readNullableOneOf(value, 'handoff_p3_status', path, RESPONSE_HANDOFF_STATUSES),
    created_at: readString(value, 'created_at', path),
    updated_at: readString(value, 'updated_at', path),
  };
}

function parseRfpDocument(value: JsonObject, path: string): RfpDocument {
  return {
    markdown_chars: readInteger(value, 'markdown_chars', path),
    markdown_words: readInteger(value, 'markdown_words', path),
    markdown_tokens_estimated: readInteger(value, 'markdown_tokens_estimated', path),
    readability: readNullableObject(value, 'readability', path, (metrics, metricsPath) => ({
      flesch_kincaid_grade: readFiniteNumber(metrics, 'flesch_kincaid_grade', metricsPath),
      gunning_fog: readFiniteNumber(metrics, 'gunning_fog', metricsPath),
      flesch_reading_ease: readFiniteNumber(metrics, 'flesch_reading_ease', metricsPath),
    })),
    readability_note: readNullableString(value, 'readability_note', path),
  };
}

function parseRfpMetadata(value: JsonObject, path: string): RfpMetadata {
  return {
    client_name: readNullableString(value, 'client_name', path),
    client_hq: readNullableOneOf(value, 'client_hq', path, CLIENT_HQS),
    currency: readNullableOneOf(value, 'currency', path, RFP_CURRENCIES),
    services_requested: readStrings(value, 'services_requested', path),
    scope: readStrings(value, 'scope', path),
    deadline: readNullableString(value, 'deadline', path),
    budget_range: readNullableString(value, 'budget_range', path),
  };
}

function parseSectionEvaluation(value: JsonObject, path: string): SectionEvaluation {
  const readability = readObject(value, 'readability', path);
  const relevance = readObject(value, 'relevance', path);
  const compliance = readObject(value, 'compliance', path);
  return {
    readability: {
      pass: readBoolean(readability, 'pass', `${path}.readability`),
      score: readability.score === null ? null : readFiniteNumber(readability, 'score', `${path}.readability`),
      details: readString(readability, 'details', `${path}.readability`),
    },
    relevance: {
      pass: readBoolean(relevance, 'pass', `${path}.relevance`),
      missing_aspects: readStrings(relevance, 'missing_aspects', `${path}.relevance`),
    },
    compliance: {
      pass: readBoolean(compliance, 'pass', `${path}.compliance`),
      rule_ids: readStrings(compliance, 'rule_ids', `${path}.compliance`),
      violations: readStrings(compliance, 'violations', `${path}.compliance`),
    },
    overall_pass: readBoolean(value, 'overall_pass', path),
  };
}

function parseSectionDraft(value: JsonObject, path: string): SectionDraft {
  return {
    section_status: readOneOf(value, 'section_status', path, SECTION_STATUSES),
    iteration: readInteger(value, 'iteration', path),
    max_iterations: readInteger(value, 'max_iterations', path),
    content: readNullableString(value, 'content', path),
    evaluation: readNullableObject(value, 'evaluation', path, parseSectionEvaluation),
  };
}

function parseRfpSection(row: JsonObject, path: string): RfpDepartmentSection {
  return {
    department_id: readOneOf(row, 'department_id', path, DEPARTMENT_IDS),
    name: readString(row, 'name', path),
    owner: readString(row, 'owner', path),
    key_aspects: readRows(row, 'key_aspects', path, (item, itemPath) => ({
      aspect: readString(item, 'aspect', itemPath),
      label: readString(item, 'label', itemPath),
      value: readString(item, 'value', itemPath),
      source_ids: readStrings(item, 'source_ids', itemPath),
    })),
    open_questions: readStrings(row, 'open_questions', path),
    source_excerpts: readRows(row, 'source_excerpts', path, (item, itemPath) => ({
      id: readString(item, 'id', itemPath),
      preview: readString(item, 'preview', itemPath),
    })),
    draft: readNullableObject(row, 'draft', path, parseSectionDraft),
  };
}

function parseRfpAnalysis(value: JsonObject, path: string): RfpAnalysisSummary {
  return {
    overview: readString(value, 'overview', path),
    workstreams: readRows(value, 'workstreams', path, (item, itemPath) => ({
      department_id: readOneOf(item, 'department_id', itemPath, DEPARTMENT_IDS),
      name: readString(item, 'name', itemPath),
      owner: readString(item, 'owner', itemPath),
      request: readString(item, 'request', itemPath),
      asks: readStrings(item, 'asks', itemPath),
    })),
    open_questions: readStrings(value, 'open_questions', path),
    conflicts: readRows(value, 'conflicts', path, (item, itemPath) => ({
      topic: readString(item, 'topic', itemPath),
      description: readString(item, 'description', itemPath),
      values: readRows(item, 'values', itemPath, (side, sidePath) => ({
        source: readString(side, 'source', sidePath),
        value: readString(side, 'value', sidePath),
      })),
    })),
    unmapped_requests: readRows(value, 'unmapped_requests', path, (item, itemPath) => ({
      request: readString(item, 'request', itemPath),
      reason: readString(item, 'reason', itemPath),
    })),
  };
}

/** De la última corrida, solo cuánto tardó y cuánto trabajo fue: los nombres de los pasos son detalle interno. */
function parseRfpRun(value: JsonObject, path: string): RfpRun {
  const duration = Date.parse(readString(value, 'finished_at', path)) - Date.parse(readString(value, 'started_at', path));
  if (Number.isNaN(duration)) throw new UnexpectedResponseError(`${path}.finished_at`, 'date', 'string');
  return {
    attempt: readInteger(value, 'attempt', path),
    duration_ms: Math.max(0, duration),
    steps: readRows(value, 'nodes', path, (node, nodePath) => readString(node, 'name', nodePath)).length,
    llm_calls: readInteger(value, 'llm_calls', path),
  };
}

export function normalizeRfpTicketList(input: unknown): RfpTicketSummary[] {
  return readRows({ tickets: input }, 'tickets', 'response', parseRfpSummary);
}

/** Del 202 de la subida solo interesa el id del ticket. */
export function normalizeRfpAccepted(input: unknown): string {
  return readString(expectObject(input, 'response'), 'ticket_id', 'response');
}

export function normalizeRfpTicket(input: unknown): RfpTicketDetail {
  const value = expectObject(input, 'response');
  return {
    ...parseRfpSummary(value, 'response'),
    rfp_id: readNullableString(value, 'rfp_id', 'response'),
    classification: readNullableObject(value, 'classification', 'response', (item, path) => ({
      is_rfp: readBoolean(item, 'is_rfp', path),
      confidence: readFiniteNumber(item, 'confidence', path),
      reason: readString(item, 'reason', path),
    })),
    document: readNullableObject(value, 'document', 'response', parseRfpDocument),
    metadata: readNullableObject(value, 'metadata', 'response', parseRfpMetadata),
    department_sections: readRows(value, 'department_sections', 'response', parseRfpSection),
    summary: readNullableObject(value, 'summary', 'response', parseRfpAnalysis),
    last_run: readNullableObject(value, 'last_run', 'response', parseRfpRun),
    last_response_run: readNullableObject(value, 'last_response_run', 'response', parseRfpRun),
  };
}
