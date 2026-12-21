import type { Metadata } from 'next';

import { RfpTicketView } from '@/components/rfp/rfp-ticket-view';

// Server Component: exporta la metadata y lee el id de la ruta (en Next 16, `params` es una promesa).
export const metadata: Metadata = {
  title: 'Solicitud de propuesta · Nexova',
  description: 'Análisis de una solicitud de propuesta: datos del cliente, departamentos y preguntas abiertas.',
};

export default async function RfpTicketPage({ params }: PageProps<'/rfp/[ticketId]'>) {
  const { ticketId } = await params;
  return <RfpTicketView key={ticketId} ticketId={ticketId} />;
}
