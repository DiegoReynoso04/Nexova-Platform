// Servicio de la base de conocimiento de ventas: única capa que llama a `POST /knowledge/query`
// (services/api/SPECS.md Parte K). Los componentes nunca hacen HTTP.
//
// Todo error que sale de aquí es `KnowledgeServiceError`, salvo la cancelación pedida por quien
// llama, que se propaga como `ApiAbortError`. El tipo de error se elige por el status y el `code`
// del cuerpo; el `detail` de la API nunca se lee para la pantalla.

import {
  ApiAbortError,
  ApiConfigError,
  ApiNetworkError,
  ApiTimeoutError,
  ApiUnauthorizedError,
  ApiUnexpectedResponseError,
  apiClient,
  type ApiClient,
  type ApiResponse,
  type JsonValue,
} from '@/lib/api-client';
import { KNOWLEDGE_TIMEOUT_MS, isQuestionValid, trimmedQuestion } from '@/lib/knowledge-format';
import { normalizeApiErrorBody, normalizeKnowledgeAnswer } from '@/services/normalizers';
import type { KnowledgeUiError } from '@/types/knowledge';

const QUERY_PATH = '/knowledge/query';

/** Los cinco 503 de la API (SPECS §61) → su tipo de error. */
const UNAVAILABLE_CODES: Readonly<Record<string, KnowledgeUiError['kind']>> = {
  knowledge_not_configured: 'not_configured',
  knowledge_rate_limited: 'rate_limited',
  knowledge_timeout: 'assistant_timeout',
  knowledge_unavailable: 'unavailable',
  knowledge_generation_failed: 'generation_failed',
};

export class KnowledgeServiceError extends Error {
  readonly uiError: KnowledgeUiError;

  constructor(uiError: KnowledgeUiError) {
    super(`Knowledge service error: ${uiError.kind}`);
    this.name = 'KnowledgeServiceError';
    this.uiError = uiError;
  }
}

export interface AskOptions {
  signal?: AbortSignal;
}

export interface KnowledgeService {
  /** La respuesta en texto plano. La pregunta se envía sin los espacios de los extremos. */
  askKnowledgeBase(question: string, options?: AskOptions): Promise<string>;
}

export interface KnowledgeServiceDependencies {
  client?: ApiClient;
  timeoutMs?: number;
}

function fail(uiError: KnowledgeUiError): KnowledgeServiceError {
  return new KnowledgeServiceError(uiError);
}

/** El `code` del cuerpo de error de la API, o `null` si el cuerpo no es el esperado. */
async function readErrorCode(response: ApiResponse): Promise<string | null> {
  try {
    return await response.json((body: JsonValue) => normalizeApiErrorBody(body).code);
  } catch (error) {
    if (error instanceof ApiUnexpectedResponseError) return null;
    throw error;
  }
}

async function readAnswer(response: ApiResponse): Promise<string> {
  if (response.status === 200) return (await response.json(normalizeKnowledgeAnswer)).answer;
  if (response.status === 422) throw fail({ kind: 'question_invalid' });
  if (response.status === 503) {
    const code = await readErrorCode(response);
    const kind = code === null ? undefined : UNAVAILABLE_CODES[code];
    throw fail({ kind: kind ?? 'unavailable' });
  }
  if (response.status >= 500) throw fail({ kind: 'server_error' });
  throw fail({ kind: 'unexpected_response' });
}

export function createKnowledgeService(dependencies: KnowledgeServiceDependencies = {}): KnowledgeService {
  const client = dependencies.client ?? apiClient;
  const timeoutMs = dependencies.timeoutMs ?? KNOWLEDGE_TIMEOUT_MS;

  return {
    async askKnowledgeBase(question, options = {}) {
      // Misma validación que la API: una pregunta vacía o demasiado larga no sale del navegador.
      if (!isQuestionValid(question)) throw fail({ kind: 'question_invalid' });
      try {
        return await client.postJson(
          QUERY_PATH,
          { question: trimmedQuestion(question) },
          { timeoutMs, signal: options.signal },
          readAnswer
        );
      } catch (error) {
        if (error instanceof KnowledgeServiceError || error instanceof ApiAbortError) throw error;
        if (error instanceof ApiConfigError) throw fail({ kind: 'config' });
        // 401: el cliente ya borró el token; el guard de rutas redirige a /login.
        if (error instanceof ApiUnauthorizedError) throw fail({ kind: 'session_expired' });
        if (error instanceof ApiTimeoutError) throw fail({ kind: 'timeout' });
        if (error instanceof ApiNetworkError) throw fail({ kind: 'network' });
        throw fail({ kind: 'unexpected_response' });
      }
    },
  };
}

const defaultService = createKnowledgeService();

export const askKnowledgeBase: KnowledgeService['askKnowledgeBase'] = (question, options) =>
  defaultService.askKnowledgeBase(question, options);
