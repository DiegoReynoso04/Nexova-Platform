import Link from 'next/link';

import { TableScroll } from '@/components/ui/table-scroll';
import { DEPARTMENT_NAMES, formatDateTime } from '@/lib/rfp-format';
import { rfpTicketHref } from '@/lib/rfp-routes';
import type { RfpTicketSummary } from '@/types/rfp';

import { StatusBadge } from './status-badge';

const HEADER = 'px-3 py-2 text-left font-medium text-ink-muted';
const CELL = 'px-3 py-2 align-top';

export function TicketTable({ tickets }: { tickets: readonly RfpTicketSummary[] }) {
  return (
    <TableScroll framed>
      <table className="w-full text-sm">
        <caption className="sr-only">Solicitudes recibidas, la más reciente primero</caption>
        <thead className="border-b border-border">
          <tr>
            <th scope="col" className={HEADER}>
              Solicitud
            </th>
            <th scope="col" className={HEADER}>
              Estado
            </th>
            <th scope="col" className={HEADER}>
              Departamentos
            </th>
            <th scope="col" className={HEADER}>
              Recibida
            </th>
          </tr>
        </thead>
        <tbody>
          {tickets.map((ticket) => (
            <tr key={ticket.ticket_id} className="border-b border-border last:border-0">
              <td className={`${CELL} min-w-40`}>
                <Link href={rfpTicketHref(ticket.ticket_id)} className="font-medium text-brand underline-offset-2 hover:underline">
                  {ticket.client_name ?? ticket.original_filename}
                </Link>
                {ticket.client_name !== null && (
                  <span className="block break-all text-xs text-ink-muted">{ticket.original_filename}</span>
                )}
              </td>
              <td className={CELL}>
                <StatusBadge status={ticket.status} pipeline={ticket.pipeline} />
              </td>
              <td className={`${CELL} text-ink-muted`}>
                {ticket.departments.length === 0 ? '—' : ticket.departments.map((id) => DEPARTMENT_NAMES[id]).join(', ')}
              </td>
              <td className={`${CELL} whitespace-nowrap text-ink-muted`}>
                <time dateTime={ticket.created_at}>{formatDateTime(ticket.created_at)}</time>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}
