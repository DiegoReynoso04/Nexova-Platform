// Presentación de /knowledge: límites de la pregunta, textos de error y del estado de carga.
// Sin HTTP ni React: lo prueba Jest (__tests__/utils/knowledge-format.test.ts).

import type { KnowledgeUiError } from '@/types/knowledge';

/** El mismo límite que la API (services/api/SPECS.md §59): por encima, 422 sin llegar al modelo. */
export const QUESTION_MAX_LENGTH = 500;

/**
 * Peor caso de la API ≈ 23 s (conexión 2 + embedding 4 + Qdrant 3 + conexión 2 + generación 12;
 * SPECS §61), más el proxy `/backend`. Por encima de esto, la petición ya no va a volver.
 */
export const KNOWLEDGE_TIMEOUT_MS = 30_000;

/** A partir de aquí la espera se explica, para que no parezca colgada. */
export const SLOW_ANSWER_AFTER_SECONDS = 8;

export function trimmedQuestion(question: string): string {
  return question.trim();
}

export function questionLength(question: string): number {
  return trimmedQuestion(question).length;
}

/** 1–500 caracteres sin los espacios de los extremos, como valida la API. */
export function isQuestionValid(question: string): boolean {
  const length = questionLength(question);
  return length > 0 && length <= QUESTION_MAX_LENGTH;
}

export function isQuestionTooLong(question: string): boolean {
  return questionLength(question) > QUESTION_MAX_LENGTH;
}

export interface LoadingCopy {
  /** Fijo: lo anuncia el lector de pantalla una vez (role="status"). */
  title: string;
  /** El contador visible; cambia cada segundo, así que la vista lo oculta al lector de pantalla. */
  elapsed: string;
  hint: string | null;
}

/** Texto del estado de carga según los segundos de espera: siempre con el contador, nunca un spinner mudo. */
export function loadingCopy(elapsedSeconds: number): LoadingCopy {
  const seconds = Math.max(0, Math.floor(elapsedSeconds));
  const title = 'Buscando en la base de conocimiento y redactando la respuesta…';
  const hint =
    seconds >= SLOW_ANSWER_AFTER_SECONDS
      ? 'Algunas respuestas tardan más: el asistente responde o avisa en menos de 30 segundos. Puedes cancelar y volver a preguntar.'
      : null;
  return { title, elapsed: `${seconds} s`, hint };
}

export interface ErrorCopy {
  title: string;
  body: string;
}

/** Textos por tipo de error. Sin códigos, URLs, modelos ni nombres de variables. */
export function knowledgeErrorCopy(error: KnowledgeUiError): ErrorCopy {
  switch (error.kind) {
    case 'rate_limited':
      return {
        title: 'Demasiadas consultas seguidas',
        body: 'El asistente está recibiendo muchas consultas. Espera un minuto y vuelve a intentarlo.',
      };
    case 'assistant_timeout':
    case 'timeout':
      return {
        title: 'El asistente no ha respondido a tiempo',
        body: 'Vuelve a intentarlo en unos segundos.',
      };
    case 'unavailable':
    case 'server_error':
      return {
        title: 'El asistente no está disponible',
        body: 'No se ha podido consultar la base de conocimiento en este momento. Vuelve a intentarlo más tarde.',
      };
    case 'generation_failed':
      return {
        title: 'No se ha podido generar una respuesta',
        body: 'Vuelve a intentarlo o reformula la pregunta.',
      };
    case 'not_configured':
    case 'config':
      return {
        title: 'El asistente no está configurado',
        body: 'Avisa al equipo técnico.',
      };
    case 'question_invalid':
      return {
        title: 'La pregunta no es válida',
        body: `Escribe una pregunta de entre 1 y ${QUESTION_MAX_LENGTH} caracteres.`,
      };
    case 'network':
      return {
        title: 'No se ha podido conectar',
        body: 'Comprueba la conexión y vuelve a intentarlo.',
      };
    case 'session_expired':
      return {
        title: 'La sesión ha caducado',
        body: 'Inicia sesión de nuevo para seguir preguntando.',
      };
    case 'unexpected_response':
      return {
        title: 'Respuesta inesperada',
        body: 'La respuesta del asistente no tiene el formato esperado. Inténtalo de nuevo.',
      };
  }
}
