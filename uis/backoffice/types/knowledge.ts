// Base de conocimiento de ventas (Hito 7, RAG): `POST /knowledge/query` (services/api/SPECS.md Parte K).

/** Respuesta 200: solo `answer`, texto plano con su lista «Fuentes:» al final. */
export interface KnowledgeAnswer {
  answer: string;
}

/**
 * Por qué no hay respuesta. Los cinco primeros son los 503 de la API (§61); el resto, de la
 * petición. La vista elige el texto por el tipo, nunca muestra el `detail` ni el código.
 */
export type KnowledgeUiError =
  | { kind: 'not_configured' }
  | { kind: 'rate_limited' }
  | { kind: 'assistant_timeout' }
  | { kind: 'unavailable' }
  | { kind: 'generation_failed' }
  | { kind: 'question_invalid' }
  | { kind: 'timeout' }
  | { kind: 'network' }
  | { kind: 'server_error' }
  | { kind: 'unexpected_response' }
  | { kind: 'config' }
  | { kind: 'session_expired' };
