import type { ReactNode } from 'react';

import {
  formatCount,
  formatPercent,
  formatSeconds,
  readabilityRows,
} from '@/lib/rfp-format';
import type { RfpClassification, RfpDepartmentSection, RfpDocument, RfpMetadata, RfpRun, RfpWorkstream } from '@/types/rfp';

export const CARD = 'flex flex-col gap-3 rounded-lg border border-border bg-surface p-4';
const MISSING = 'No lo indica';

export function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <h2 id={id} className="text-base font-semibold text-ink">
        {title}
      </h2>
      {children}
    </section>
  );
}

export function TextList({ items }: { items: readonly string[] }) {
  return (
    <ul className="flex list-disc flex-col gap-1 pl-5 text-sm text-ink">
      {items.map((item, index) => (
        <li key={`${index}-${item}`} className="break-words">
          {item}
        </li>
      ))}
    </ul>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs font-medium text-ink-muted">{label}</dt>
      <dd className="break-words text-sm text-ink">{children}</dd>
    </div>
  );
}

function Value({ value }: { value: string | null }) {
  return value === null ? <span className="text-ink-muted">{MISSING}</span> : <>{value}</>;
}

export function MetadataCard({ metadata, rfpId }: { metadata: RfpMetadata; rfpId: string | null }) {
  return (
    <dl className={`${CARD} sm:grid sm:grid-cols-2 lg:grid-cols-3`}>
      <Row label="Cliente">
        <Value value={metadata.client_name} />
      </Row>
      <Row label="Sede">
        <Value value={metadata.client_hq} />
      </Row>
      <Row label="Moneda de la propuesta">
        {metadata.currency ?? <span className="text-ink-muted">Pendiente de confirmar la sede</span>}
      </Row>
      <Row label="Plazo, como lo escribe el cliente">
        <Value value={metadata.deadline} />
      </Row>
      <Row label="Presupuesto">
        <Value value={metadata.budget_range} />
      </Row>
      <Row label="Referencia del documento">
        <Value value={rfpId} />
      </Row>
      <div className="flex flex-col gap-3 sm:col-span-2 lg:col-span-3">
        <Row label="Servicios que pide">
          {metadata.services_requested.length === 0 ? <Value value={null} /> : <TextList items={metadata.services_requested} />}
        </Row>
        {metadata.scope.length > 0 && (
          <Row label="Alcance">
            <TextList items={metadata.scope} />
          </Row>
        )}
      </div>
    </dl>
  );
}

/** Un departamento: a quién pedírselo, qué pedirle, qué dice la RFP y qué falta. */
export function DepartmentCard({ section, workstream }: { section: RfpDepartmentSection; workstream: RfpWorkstream | null }) {
  const headingId = `rfp-department-${section.department_id}`;
  return (
    <article aria-labelledby={headingId} className={CARD}>
      <header className="flex flex-col gap-0.5">
        <h3 id={headingId} className="text-sm font-semibold text-ink">
          {section.name}
        </h3>
        <p className="text-sm text-ink-muted">
          Responsable: <span className="font-medium text-ink">{section.owner}</span>
        </p>
      </header>
      {workstream !== null && (
        <div className="flex flex-col gap-2">
          <p className="break-words text-sm text-ink">{workstream.request}</p>
          {workstream.asks.length > 0 && <TextList items={workstream.asks} />}
        </div>
      )}
      <div className="flex flex-col gap-2">
        <h4 className="text-xs font-medium text-ink-muted">Lo que dice la solicitud</h4>
        {section.key_aspects.length === 0 ? (
          <p className="text-sm text-ink-muted">No da ningún dato concreto para este departamento.</p>
        ) : (
          <dl className="flex flex-col gap-2">
            {section.key_aspects.map((item, index) => (
              <Row key={`${index}-${item.aspect}`} label={item.label}>
                {item.value} <span className="text-xs text-ink-muted">({item.source_ids.join(', ')})</span>
              </Row>
            ))}
          </dl>
        )}
      </div>
      {section.open_questions.length > 0 && (
        <div className="flex flex-col gap-2 rounded-control bg-warning-surface p-3">
          <h4 className="text-xs font-medium text-warning-ink">Preguntas abiertas</h4>
          <TextList items={section.open_questions} />
        </div>
      )}
      <details className="text-sm">
        <summary className="cursor-pointer text-xs text-ink-muted">Fragmentos del documento que lo respaldan</summary>
        <dl className="mt-2 flex flex-col gap-2">
          {section.source_excerpts.map((excerpt) => (
            <Row key={excerpt.id} label={excerpt.id}>
              {excerpt.preview}
            </Row>
          ))}
        </dl>
      </details>
    </article>
  );
}

export interface DocumentCardProps {
  document: RfpDocument;
  classification: RfpClassification | null;
  run: RfpRun | null;
}

export function DocumentCard({ document, classification, run }: DocumentCardProps) {
  return (
    <div className={CARD}>
      <dl className="flex flex-col gap-3 sm:grid sm:grid-cols-3">
        {document.readability !== null &&
          readabilityRows(document.readability).map((row) => (
            <Row key={row.label} label={row.label}>
              {row.value} <span className="block text-xs text-ink-muted">{row.help}</span>
            </Row>
          ))}
        <Row label="Extensión">
          {formatCount(document.markdown_words)} palabras
          <span className="block text-xs text-ink-muted">≈ {formatCount(document.markdown_tokens_estimated)} tokens</span>
        </Row>
        {classification !== null && <Row label="Confianza de la clasificación">{formatPercent(classification.confidence)}</Row>}
        {run !== null && (
          <Row label="Análisis">
            {formatSeconds(run.duration_ms)}
            <span className="block text-xs text-ink-muted">
              Intento {run.attempt} · pasos: {run.steps} · consultas al asistente: {run.llm_calls}
            </span>
          </Row>
        )}
      </dl>
      {document.readability_note !== null && <p className="text-sm text-ink-muted">Legibilidad: {document.readability_note}</p>}
    </div>
  );
}
