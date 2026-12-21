// Bandeja de /rfp: la lista (que se actualiza sola mientras haya algún análisis pendiente) y la subida
// de uno o varios PDF. Cada archivo es independiente: si uno se rechaza, los demás se suben igual.

import { useCallback, useEffect, useReducer, useState } from 'react';

import { ApiAbortError } from '@/lib/api-client';
import { nextPollMs } from '@/lib/rfp-format';
import { RfpServiceError, listRfpTickets, uploadRfp } from '@/services/rfp.service';
import type { RfpTicketSummary, RfpUiError } from '@/types/rfp';

import { createLiveSession, initialLiveState, liveReducer, type LiveState } from '@/hooks/rfp-live-data';

export interface UploadResult {
  filename: string;
  /** El ticket creado, o `null` si la subida falló (con su motivo). */
  ticketId: string | null;
  error: RfpUiError | null;
}

export interface UploadState {
  /** Archivo que se está subiendo ahora, o `null`. */
  uploading: string | null;
  results: UploadResult[];
}

export type UploadAction =
  | { type: 'upload_started' }
  | { type: 'file_started'; filename: string }
  | { type: 'file_finished'; result: UploadResult }
  | { type: 'upload_finished' };

export const INITIAL_UPLOAD_STATE: UploadState = { uploading: null, results: [] };

export function uploadReducer(state: UploadState, action: UploadAction): UploadState {
  switch (action.type) {
    case 'upload_started':
      return INITIAL_UPLOAD_STATE;
    case 'file_started':
      return { ...state, uploading: action.filename };
    case 'file_finished':
      return { ...state, results: [...state.results, action.result] };
    case 'upload_finished':
      return { ...state, uploading: null };
  }
}

export interface UploadSession {
  activate(): void;
  dispose(): void;
  /** Sube los archivos de uno en uno. Un segundo envío mientras hay otro en curso se ignora. */
  upload(files: readonly File[]): Promise<void>;
}

export function createUploadSession(
  dispatch: (action: UploadAction) => void,
  dependencies: { upload: typeof uploadRfp; onUploaded: () => void }
): UploadSession {
  let active = false;
  let controller: AbortController | null = null;

  async function uploadOne(file: File, signal: AbortSignal): Promise<UploadResult | null> {
    try {
      return { filename: file.name, ticketId: await dependencies.upload(file, { signal }), error: null };
    } catch (error) {
      if (error instanceof ApiAbortError) return null;
      const uiError: RfpUiError = error instanceof RfpServiceError ? error.uiError : { kind: 'unexpected_response' };
      return { filename: file.name, ticketId: null, error: uiError };
    }
  }

  return {
    activate() {
      active = true;
    },
    dispose() {
      active = false;
      controller?.abort();
      controller = null;
    },
    async upload(files) {
      if (!active || controller !== null || files.length === 0) return;
      const own = new AbortController();
      controller = own;
      dispatch({ type: 'upload_started' });
      for (const file of files) {
        dispatch({ type: 'file_started', filename: file.name });
        const result = await uploadOne(file, own.signal);
        if (result === null || own.signal.aborted) return;
        dispatch({ type: 'file_finished', result });
        if (result.ticketId !== null) dependencies.onUploaded();
      }
      controller = null;
      dispatch({ type: 'upload_finished' });
    },
  };
}

export interface UseRfpInboxResult extends LiveState<RfpTicketSummary[]> {
  upload: UploadState;
  reload: () => void;
  uploadFiles: (files: readonly File[]) => void;
}

export function useRfpInbox(): UseRfpInboxResult {
  const [state, dispatch] = useReducer(liveReducer<RfpTicketSummary[]>, undefined, initialLiveState<RfpTicketSummary[]>);
  const [upload, dispatchUpload] = useReducer(uploadReducer, INITIAL_UPLOAD_STATE);
  const [sessions] = useState(() => {
    const list = createLiveSession<RfpTicketSummary[]>(dispatch, { read: listRfpTickets, nextDelayMs: nextPollMs });
    return { list, upload: createUploadSession(dispatchUpload, { upload: uploadRfp, onUploaded: () => void list.reload() }) };
  });

  useEffect(() => {
    sessions.list.activate();
    sessions.upload.activate();
    return () => {
      sessions.list.dispose();
      sessions.upload.dispose();
    };
  }, [sessions]);

  const reload = useCallback(() => void sessions.list.reload(), [sessions]);
  const uploadFiles = useCallback((files: readonly File[]) => void sessions.upload.upload(files), [sessions]);
  return { ...state, upload, reload, uploadFiles };
}
