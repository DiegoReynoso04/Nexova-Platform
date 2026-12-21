// Detalle de una RFP (`/rfp/[ticketId]`): se actualiza solo mientras el análisis no ha terminado.

import { useCallback, useEffect, useReducer, useState } from 'react';

import { nextPollMs } from '@/lib/rfp-format';
import { getRfpTicket } from '@/services/rfp.service';
import type { RfpTicketDetail } from '@/types/rfp';

import { createLiveSession, initialLiveState, liveReducer, type LiveState } from '@/hooks/rfp-live-data';

export interface UseRfpTicketResult extends LiveState<RfpTicketDetail> {
  reload: () => void;
}

/** La página monta la vista con `key={ticketId}`: cada ticket tiene su propia sesión. */
export function useRfpTicket(ticketId: string): UseRfpTicketResult {
  const [state, dispatch] = useReducer(liveReducer<RfpTicketDetail>, undefined, initialLiveState<RfpTicketDetail>);
  const [session] = useState(() =>
    createLiveSession<RfpTicketDetail>(dispatch, {
      read: (options) => getRfpTicket(ticketId, options),
      nextDelayMs: (ticket) => nextPollMs([ticket]),
    })
  );

  useEffect(() => {
    session.activate();
    return () => session.dispose();
  }, [session]);

  const reload = useCallback(() => void session.reload(), [session]);
  return { ...state, reload };
}
