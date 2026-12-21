// Datos de /rfp que se actualizan solos: la bandeja y el detalle comparten este reducer y esta sesión
// (sin React, como en el resto de hooks). Tras cada lectura, `nextDelayMs` dice cuánto esperar para
// la siguiente, o `null` si ya nada va a cambiar. Un fallo al actualizar no borra lo que hay en pantalla.

import { ApiAbortError } from '@/lib/api-client';
import { FAILED_POLL_MS } from '@/lib/rfp-format';
import { RfpServiceError } from '@/services/rfp.service';
import type { RfpUiError } from '@/types/rfp';

export interface LiveState<T> {
  data: T | null;
  /** La primera lectura o una que pidió el usuario; las automáticas no se anuncian. */
  loading: boolean;
  error: RfpUiError | null;
}

export type LiveAction<T> =
  | { type: 'load_started' }
  | { type: 'load_succeeded'; data: T }
  | { type: 'load_failed'; error: RfpUiError };

export function initialLiveState<T>(): LiveState<T> {
  return { data: null, loading: true, error: null };
}

export function liveReducer<T>(state: LiveState<T>, action: LiveAction<T>): LiveState<T> {
  switch (action.type) {
    case 'load_started':
      return { ...state, loading: true };
    case 'load_succeeded':
      return { data: action.data, loading: false, error: null };
    case 'load_failed':
      return { ...state, loading: false, error: action.error };
  }
}

export interface LiveSource<T> {
  read: (options: { signal: AbortSignal }) => Promise<T>;
  nextDelayMs: (data: T) => number | null;
}

type Timer = ReturnType<typeof setTimeout>;

/** El reloj del navegador; los tests pasan uno que avanza a mano. */
export interface LiveClock {
  setTimer: (callback: () => void, ms: number) => Timer;
  clearTimer: (timer: Timer) => void;
}

export interface LiveSession {
  /** Primera lectura y, si hace falta, las siguientes. Compatible con StrictMode. */
  activate(): void;
  /** Cancela la petición y la espera en curso; no despacha nada más. */
  dispose(): void;
  reload(): Promise<void>;
}

const BROWSER_CLOCK: LiveClock = {
  setTimer: (callback, ms) => setTimeout(callback, ms),
  clearTimer: (timer) => clearTimeout(timer),
};

export function createLiveSession<T>(
  dispatch: (action: LiveAction<T>) => void,
  source: LiveSource<T>,
  clock: LiveClock = BROWSER_CLOCK
): LiveSession {
  let active = false;
  let run = 0;
  let received = false;
  let controller: AbortController | null = null;
  let timer: Timer | null = null;

  function stop(): void {
    run += 1;
    controller?.abort();
    controller = null;
    if (timer !== null) clock.clearTimer(timer);
    timer = null;
  }

  function schedule(ms: number | null): void {
    if (ms !== null) timer = clock.setTimer(() => void load(false), ms);
  }

  async function load(visible: boolean): Promise<void> {
    if (!active) return;
    stop();
    const current = run;
    const own = new AbortController();
    controller = own;
    const isCurrent = () => active && current === run;
    if (visible) dispatch({ type: 'load_started' });
    try {
      const data = await source.read({ signal: own.signal });
      if (!isCurrent()) return;
      received = true;
      dispatch({ type: 'load_succeeded', data });
      schedule(source.nextDelayMs(data));
    } catch (error) {
      if (!isCurrent() || error instanceof ApiAbortError) return;
      const uiError: RfpUiError = error instanceof RfpServiceError ? error.uiError : { kind: 'unexpected_response' };
      dispatch({ type: 'load_failed', error: uiError });
      // Con datos en pantalla se sigue intentando, más despacio. Sin ellos, espera a «Reintentar».
      if (received && uiError.kind !== 'session_expired') schedule(FAILED_POLL_MS);
    }
  }

  return {
    activate() {
      if (active) return;
      active = true;
      void load(true);
    },
    dispose() {
      active = false;
      stop();
    },
    reload: () => load(true),
  };
}
