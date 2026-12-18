// Rutas de las páginas de la recepción de RFPs (Hito 9): la bandeja y el detalle de un ticket.
export const RFP_PATH = '/rfp';

export function rfpTicketHref(ticketId: string): `/rfp/${string}` {
  return `${RFP_PATH}/${encodeURIComponent(ticketId)}`;
}
