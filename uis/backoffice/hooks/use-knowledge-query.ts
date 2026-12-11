// Estado de /knowledge (`POST /knowledge/query`): reducer puro + sesión sin React (cancelación y
// carreras) + hook, como el resto de hooks del backoffice.
//
// Una pregunta a la vez: preguntar de nuevo cancela la anterior. Mientras espera, la vista
// muestra los segundos transcurridos (no parece colgada) y un botón para cancelar. La respuesta
// y la pregunta a la que responde solo viven en memoria: nada se guarda en el navegador.

import { useCallback, useEffect, useReducer, useState } from 'react';

import { ApiAbortError } from '@/lib/api-client';
import { isQuestionValid, trimmedQuestion } from '@/lib/knowledge-format';
import { KnowledgeServiceError, askKnowledgeBase } from '@/services/knowledge.service';
import type { KnowledgeUiError } from '@/types/knowledge';

export type KnowledgeStatus = 'idle' | 'loading' | 'success' | 'error';

export interface KnowledgeState {
  /** Lo que hay escrito en el campo. */
  draft: string;
  status: KnowledgeStatus;
  /** La pregunta enviada (sin espacios en los extremos): a la que corresponde la respuesta o el error. */
  askedQuestion: string | null;
  answer: string | null;
  error: KnowledgeUiError | null;
  /** `Date.now()` del envío en curso; `null` si no hay ninguno. */
  startedAt: number | null;
}

export type KnowledgeAction =
  | { type: 'draft_changed'; draft: string }
  | { type: 'ask_started'; question: string; startedAt: number }
  | { type: 'ask_succeeded'; answer: string }
  | { type: 'ask_failed'; error: KnowledgeUiError }
  | { type: 'ask_cancelled' };

export const INITIAL_KNOWLEDGE_STATE: KnowledgeState = {
  draft: '',
  status: 'idle',
  askedQuestion: null,
  answer: null,
  error: null,
  startedAt: null,
};

export function knowledgeReducer(state: KnowledgeState, action: KnowledgeAction): KnowledgeState {
  switch (action.type) {
    case 'draft_changed':
      return { ...state, draft: action.draft };
    case 'ask_started':
      // La respuesta anterior se retira: bajo la pregunta nueva confundiría.
      return { ...state, status: 'loading', askedQuestion: action.question, answer: null, error: null, startedAt: action.startedAt };
    case 'ask_succeeded':
      return { ...state, status: 'success', answer: action.answer, error: null, startedAt: null };
    case 'ask_failed':
      return { ...state, status: 'error', answer: null, error: action.error, startedAt: null };
    case 'ask_cancelled':
      return { ...state, status: 'idle', askedQuestion: null, answer: null, error: null, startedAt: null };
  }
}

/** El botón «Preguntar»: una pregunta válida y ninguna en curso. */
export function canAsk(state: KnowledgeState): boolean {
  return state.status !== 'loading' && isQuestionValid(state.draft);
}

/** Segundos enteros desde el envío; 0 si no hay ninguno en curso. */
export function elapsedSeconds(state: KnowledgeState, now: number): number {
  if (state.startedAt === null) return 0;
  return Math.max(0, Math.floor((now - state.startedAt) / 1000));
}

export interface KnowledgeDependencies {
  askKnowledgeBase: typeof askKnowledgeBase;
  now: () => number;
}

export interface KnowledgeSession {
  activate(): void;
  dispose(): void;
  ask(question: string): Promise<void>;
  cancel(): void;
}

const FALLBACK_ERROR: KnowledgeUiError = { kind: 'unexpected_response' };

export function createKnowledgeSession(
  dispatch: (action: KnowledgeAction) => void,
  dependencies: KnowledgeDependencies = { askKnowledgeBase, now: Date.now }
): KnowledgeSession {
  let active = false;
  let run = 0;
  let controller: AbortController | null = null;

  async function ask(question: string): Promise<void> {
    // Sin petición si la pregunta no es válida: el botón ya está deshabilitado, esto es la red de seguridad.
    if (!active || !isQuestionValid(question)) return;
    run += 1;
    controller?.abort();
    const current = run;
    const ownController = new AbortController();
    controller = ownController;
    dispatch({ type: 'ask_started', question: trimmedQuestion(question), startedAt: dependencies.now() });

    try {
      const answer = await dependencies.askKnowledgeBase(question, { signal: ownController.signal });
      if (!active || current !== run) return;
      dispatch({ type: 'ask_succeeded', answer });
    } catch (error) {
      if (!active || current !== run || error instanceof ApiAbortError) return;
      dispatch({ type: 'ask_failed', error: error instanceof KnowledgeServiceError ? error.uiError : FALLBACK_ERROR });
    } finally {
      if (controller === ownController) controller = null;
    }
  }

  return {
    activate() {
      active = true;
    },

    dispose() {
      active = false;
      run += 1;
      controller?.abort();
      controller = null;
    },

    ask,

    cancel() {
      if (controller === null) return;
      run += 1;
      controller.abort();
      controller = null;
      dispatch({ type: 'ask_cancelled' });
    },
  };
}

export interface UseKnowledgeQueryResult {
  state: KnowledgeState;
  canAsk: boolean;
  /** Segundos de espera de la pregunta en curso (se actualiza cada segundo mientras carga). */
  elapsedSeconds: number;
  setDraft: (draft: string) => void;
  ask: () => void;
  /** Vuelve a enviar la última pregunta (tras un error). */
  retry: () => void;
  cancel: () => void;
}

export function useKnowledgeQuery(): UseKnowledgeQueryResult {
  const [state, dispatch] = useReducer(knowledgeReducer, INITIAL_KNOWLEDGE_STATE);
  const [session] = useState(() => createKnowledgeSession(dispatch));
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    session.activate();
    return () => session.dispose();
  }, [session]);

  // Un tic por segundo solo mientras hay una pregunta en curso.
  useEffect(() => {
    if (state.startedAt === null) return undefined;
    const interval = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(interval);
  }, [state.startedAt]);

  const setDraft = useCallback((draft: string) => dispatch({ type: 'draft_changed', draft }), []);
  const ask = useCallback(() => void session.ask(state.draft), [session, state.draft]);
  const retry = useCallback(() => {
    if (state.askedQuestion !== null) void session.ask(state.askedQuestion);
  }, [session, state.askedQuestion]);
  const cancel = useCallback(() => session.cancel(), [session]);

  return {
    state,
    canAsk: canAsk(state),
    // Al empezar, `now` puede ser anterior a `startedAt`: `elapsedSeconds` lo deja en 0.
    elapsedSeconds: elapsedSeconds(state, now),
    setDraft,
    ask,
    retry,
    cancel,
  };
}
