'use client';

// /rfp/[ticketId]: el análisis de una solicitud y los borradores de su respuesta. Solo interactúa a través de `hooks/use-rfp-ticket.ts`,
// que la actualiza sola mientras quede trabajo por hacer. Todo lo que viene del documento o del
// asistente se pinta como texto, nunca como HTML.

import Link from 'next/link';

import { Alert } from '@/components/ui/alert';
import { LoadingSpinner } from '@/components/ui/loading-spinner';
import { useRfpTicket } from '@/hooks/use-rfp-ticket';
import { failureCopy, formatDateTime } from '@/lib/rfp-format';
import { RFP_PATH } from '@/lib/rfp-routes';
import type { RfpAnalysisSummary, RfpTicketDetail } from '@/types/rfp';

import { DepartmentCard, DocumentCard, MetadataCard, Section, TextList } from './detail-parts';
import { ResponseDrafts } from './response-drafts';
import { RfpError } from './rfp-error';
import { StatusBadge } from './status-badge';

function Progress({ ticket }: { ticket: RfpTicketDetail }) {
  if (ticket.pipeline.state === null) return null;
  const analysing = ticket.status === 'analizando';
  if (ticket.pipeline.state === 'failed') {
    return (
      <Alert variant="error" title={analysing ? 'No se ha podido completar el análisis' : 'No se ha podido completar la respuesta'}>
        <p>{failureCopy(ticket.pipeline.error_cause)}</p>
        <p>
          {analysing
            ? 'La solicitud no está descartada: queda pendiente de que el equipo técnico la vuelva a analizar.'
            : 'El análisis y los borradores ya evaluados se conservan: queda pendiente de que el equipo técnico la retome.'}
        </p>
      </Alert>
    );
  }
  return (
    <p role="status" className="flex items-center gap-3 rounded-lg border border-dashed border-border bg-surface p-4 text-sm text-ink">
      <LoadingSpinner size="sm" />
      {ticket.pipeline.error_cause === null
        ? `${analysing ? 'Analizando la solicitud' : 'Preparando los borradores de la respuesta'}. Esta página se actualiza sola.`
        : 'El último intento falló y se va a repetir solo en un momento.'}
    </p>
  );
}

function Pending({ summary }: { summary: RfpAnalysisSummary }) {
  return (
    <>
      {summary.conflicts.length > 0 && (
        <Section id="rfp-conflicts" title="Contradicciones en el documento">
          {summary.conflicts.map((conflict) => (
            <Alert key={conflict.topic} variant="info" title={conflict.topic}>
              <p>{conflict.description}</p>
              <TextList items={conflict.values.map((side) => `${side.source}: ${side.value}`)} />
            </Alert>
          ))}
        </Section>
      )}
      {summary.open_questions.length > 0 && (
        <Section id="rfp-questions" title="Preguntas generales para el cliente">
          <TextList items={summary.open_questions} />
        </Section>
      )}
      {summary.unmapped_requests.length > 0 && (
        <Section id="rfp-unmapped" title="Lo que ningún departamento cubre">
          <TextList items={summary.unmapped_requests.map((item) => `${item.request} — ${item.reason}`)} />
        </Section>
      )}
    </>
  );
}

function TicketDetail({ ticket }: { ticket: RfpTicketDetail }) {
  const { summary } = ticket;
  return (
    <>
      <header className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="break-words text-lg font-semibold text-ink">{ticket.metadata?.client_name ?? ticket.original_filename}</h1>
          <StatusBadge ticket={ticket} />
        </div>
        <p className="break-words text-sm text-ink-muted">
          {ticket.metadata?.client_name != null && `${ticket.original_filename} · `}Recibida el <time dateTime={ticket.created_at}>{formatDateTime(ticket.created_at)}</time>
        </p>
      </header>

      <Progress ticket={ticket} />

      {ticket.status === 'descartado' && ticket.classification !== null && (
        <Alert variant="info" title="Descartado: no es una solicitud de propuesta">
          {ticket.classification.reason}
        </Alert>
      )}

      {summary !== null && <p className="max-w-prose break-words text-sm leading-relaxed text-ink">{summary.overview}</p>}

      <ResponseDrafts sections={ticket.department_sections} run={ticket.last_response_run} />

      {summary !== null && ticket.department_sections.length > 0 && (
        <Section id="rfp-departments" title="Qué pedir a quién">
          <div className="grid gap-4 lg:grid-cols-2">
            {ticket.department_sections.map((section) => (
              <DepartmentCard
                key={section.department_id}
                section={section}
                workstream={summary.workstreams.find((item) => item.department_id === section.department_id) ?? null}
              />
            ))}
          </div>
        </Section>
      )}

      {summary !== null && <Pending summary={summary} />}

      {ticket.metadata !== null && (
        <Section id="rfp-metadata" title="Datos de la solicitud">
          <MetadataCard metadata={ticket.metadata} rfpId={ticket.rfp_id} />
        </Section>
      )}

      {ticket.document !== null && (
        <Section id="rfp-document" title="Documento y análisis">
          <DocumentCard document={ticket.document} classification={ticket.classification} run={ticket.last_run} />
        </Section>
      )}
    </>
  );
}

export function RfpTicketView({ ticketId }: { ticketId: string }) {
  const { data, loading, error, reload } = useRfpTicket(ticketId);

  return (
    <div className="flex flex-col gap-6">
      <Link href={RFP_PATH} className="self-start text-sm text-brand underline-offset-2 hover:underline">
        ← Todas las solicitudes
      </Link>
      {error !== null && <RfpError error={error} onRetry={reload} />}
      {data === null && loading && (
        <p role="status" className="flex items-center gap-2 text-sm text-ink-muted">
          <LoadingSpinner size="sm" /> Cargando la solicitud…
        </p>
      )}
      {data !== null && <TicketDetail ticket={data} />}
    </div>
  );
}
