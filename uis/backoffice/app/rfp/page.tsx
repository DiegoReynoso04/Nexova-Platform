import type { Metadata } from 'next';

import { RfpInboxView } from '@/components/rfp/rfp-inbox-view';

// Server Component: exporta la metadata y renderiza la vista interactiva.
export const metadata: Metadata = {
  title: 'Recepción de RFPs · Nexova',
  description: 'Subida de solicitudes de propuesta en PDF y estado de su análisis y su respuesta por departamento.',
};

export default function RfpPage() {
  return (
    <>
      <div className="flex flex-col gap-2">
        <h1 className="text-lg font-semibold text-ink">Recepción de RFPs</h1>
        <p className="text-sm text-ink-muted">
          Sube el PDF de una solicitud de propuesta. El análisis decide si lo es, reúne los datos del cliente y dice qué
          hay que pedir a cada departamento. Después se preparan y se evalúan los borradores de la respuesta.
        </p>
      </div>
      <RfpInboxView />
    </>
  );
}
