'use client';

// /rfp: subir solicitudes de propuesta y ver cómo van su análisis y su respuesta. Solo interactúa a través de
// `hooks/use-rfp-inbox.ts`; la lista se actualiza sola mientras haya alguna en proceso.

import { LoadingSpinner } from '@/components/ui/loading-spinner';
import { useRfpInbox } from '@/hooks/use-rfp-inbox';

import { RfpError } from './rfp-error';
import { TicketTable } from './ticket-table';
import { UploadForm } from './upload-form';

export function RfpInboxView() {
  const { data, loading, error, upload, reload, uploadFiles } = useRfpInbox();

  return (
    <div className="flex flex-col gap-6">
      <UploadForm upload={upload} onUpload={uploadFiles} />
      <section aria-labelledby="rfp-tickets-title" className="flex min-h-32 flex-col gap-3">
        <h2 id="rfp-tickets-title" className="text-base font-semibold text-ink">
          Solicitudes recibidas
        </h2>
        {error !== null && <RfpError error={error} onRetry={reload} />}
        {data === null && loading && (
          <p role="status" className="flex items-center gap-2 text-sm text-ink-muted">
            <LoadingSpinner size="sm" /> Cargando solicitudes…
          </p>
        )}
        {data !== null && data.length === 0 && (
          <p className="rounded-lg border border-dashed border-border bg-surface p-4 text-sm text-ink-muted">
            Todavía no se ha recibido ninguna solicitud. Sube el primer PDF.
          </p>
        )}
        {data !== null && data.length > 0 && <TicketTable tickets={data} />}
      </section>
    </div>
  );
}
