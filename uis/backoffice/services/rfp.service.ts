// Servicio de la recepción de RFPs: única capa que llama a `/rfp/tickets` (services/api/SPECS.md
// Parte M). Los componentes nunca hacen HTTP.
//
// Todo error que sale de aquí es `RfpServiceError`, salvo la cancelación pedida por quien llama, que
// se propaga como `ApiAbortError`. El PDF no se lee en JavaScript: el `File` va directo al formulario.

import {
  ApiAbortError,
  ApiConfigError,
  ApiNetworkError,
  ApiTimeoutError,
  ApiUnauthorizedError,
  apiClient,
  type ApiClient,
  type ApiResponse,
} from '@/lib/api-client';
import { CLIENT_MAX_FILE_BYTES } from '@/services/incidents.service';
import { normalizeRfpAccepted, normalizeRfpTicket, normalizeRfpTicketList } from '@/services/normalizers';
import type { RfpTicketDetail, RfpTicketSummary, RfpUiError } from '@/types/rfp';

const TICKETS_PATH = '/rfp/tickets';

export const UPLOAD_TIMEOUT_MS = 30_000;
export const READ_TIMEOUT_MS = 15_000;

export class RfpServiceError extends Error {
  readonly uiError: RfpUiError;

  constructor(uiError: RfpUiError) {
    super(`RFP service error: ${uiError.kind}`);
    this.name = 'RfpServiceError';
    this.uiError = uiError;
  }
}

export interface CallOptions {
  signal?: AbortSignal;
}

export interface RfpService {
  /** Sube un PDF y devuelve el id de su ticket. El análisis sigue en segundo plano. */
  uploadRfp(file: File, options?: CallOptions): Promise<string>;
  listRfpTickets(options?: CallOptions): Promise<RfpTicketSummary[]>;
  getRfpTicket(ticketId: string, options?: CallOptions): Promise<RfpTicketDetail>;
}

export interface RfpServiceDependencies {
  client?: ApiClient;
  timeouts?: { uploadMs: number; readMs: number };
}

function fail(uiError: RfpUiError): RfpServiceError {
  return new RfpServiceError(uiError);
}

/** Solo UX: la extensión y el tamaño. La API vuelve a comprobarlos, y también el contenido. */
export function precheckPdf(file: Pick<File, 'name' | 'size'>): RfpUiError | null {
  if (!file.name.trim().toLowerCase().endsWith('.pdf')) return { kind: 'not_a_pdf' };
  if (file.size > CLIENT_MAX_FILE_BYTES) return { kind: 'file_too_large' };
  return null;
}

/** Manda el status: el cuerpo de error de la API no se lee. */
export function rfpErrorFromStatus(status: number): RfpUiError {
  if (status === 400) return { kind: 'invalid_pdf' };
  // 422: un id que no es un UUID en la dirección de la página.
  if (status === 404 || status === 422) return { kind: 'not_found' };
  if (status === 413) return { kind: 'file_too_large' };
  if (status === 415) return { kind: 'not_a_pdf' };
  if (status === 503) return { kind: 'unavailable' };
  if (status >= 500) return { kind: 'server_error' };
  return { kind: 'unexpected_response' };
}

function expectStatus(response: ApiResponse, expected: number): void {
  if (response.status !== expected) throw fail(rfpErrorFromStatus(response.status));
}

async function guarded<T>(operation: () => Promise<T>): Promise<T> {
  try {
    return await operation();
  } catch (error) {
    if (error instanceof RfpServiceError || error instanceof ApiAbortError) throw error;
    if (error instanceof ApiConfigError) throw fail({ kind: 'config' });
    // 401: el cliente ya borró el token; el guard de rutas redirige a /login.
    if (error instanceof ApiUnauthorizedError) throw fail({ kind: 'session_expired' });
    if (error instanceof ApiTimeoutError) throw fail({ kind: 'timeout' });
    if (error instanceof ApiNetworkError) throw fail({ kind: 'network' });
    throw fail({ kind: 'unexpected_response' });
  }
}

export function createRfpService(dependencies: RfpServiceDependencies = {}): RfpService {
  const client = dependencies.client ?? apiClient;
  const uploadMs = dependencies.timeouts?.uploadMs ?? UPLOAD_TIMEOUT_MS;
  const readMs = dependencies.timeouts?.readMs ?? READ_TIMEOUT_MS;

  return {
    uploadRfp: (file, options = {}) =>
      guarded(async () => {
        const rejected = precheckPdf(file);
        if (rejected !== null) throw fail(rejected);
        const form = new FormData();
        form.append('file', file, file.name);
        return client.postForm(TICKETS_PATH, form, { timeoutMs: uploadMs, signal: options.signal }, async (response) => {
          expectStatus(response, 202);
          return response.json(normalizeRfpAccepted);
        });
      }),

    listRfpTickets: (options = {}) =>
      guarded(() =>
        client.get(TICKETS_PATH, { timeoutMs: readMs, signal: options.signal }, async (response) => {
          expectStatus(response, 200);
          return response.json(normalizeRfpTicketList);
        })
      ),

    getRfpTicket: (ticketId, options = {}) =>
      guarded(() =>
        client.get(
          `${TICKETS_PATH}/${encodeURIComponent(ticketId)}`,
          { timeoutMs: readMs, signal: options.signal },
          async (response) => {
            expectStatus(response, 200);
            return response.json(normalizeRfpTicket);
          }
        )
      ),
  };
}

const defaultService = createRfpService();

export const uploadRfp: RfpService['uploadRfp'] = (file, options) => defaultService.uploadRfp(file, options);
export const listRfpTickets: RfpService['listRfpTickets'] = (options) => defaultService.listRfpTickets(options);
export const getRfpTicket: RfpService['getRfpTicket'] = (ticketId, options) => defaultService.getRfpTicket(ticketId, options);
