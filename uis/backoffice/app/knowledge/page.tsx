import type { Metadata } from 'next';

import { KnowledgeQueryView } from '@/components/knowledge/knowledge-query-view';

// Server Component: exporta la metadata y renderiza la vista interactiva.
export const metadata: Metadata = {
  title: 'Base de conocimiento · Nexova',
  description:
    'Preguntas comerciales sobre líneas de servicio, tarifas, proceso y plazos de contratación y objeciones de clientes, respondidas con la base de conocimiento de ventas.',
};

export default function KnowledgePage() {
  return (
    <>
      <div className="flex flex-col gap-2">
        <h1 className="text-lg font-semibold text-ink">Base de conocimiento de ventas</h1>
        <p className="text-sm text-ink-muted">
          Pregunta por las líneas de servicio, las tarifas, el proceso y los plazos de contratación o cómo responder a
          una objeción de un cliente. Si la base de conocimiento no tiene la información, la respuesta lo dice.
        </p>
      </div>
      <KnowledgeQueryView />
    </>
  );
}
