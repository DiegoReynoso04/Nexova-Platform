// Los borradores de la respuesta, uno por departamento, con lo que dijeron los evaluadores. El borrador es
// texto de un modelo: se pinta tal cual (`whitespace-pre-line`), nunca como HTML.

import { evaluationRows, formatSeconds, iterationCopy, reviewReasons, sectionCopy, type CheckRow } from '@/lib/rfp-format';
import type { RfpDepartmentSection, RfpRun, SectionDraft, SectionEvaluation } from '@/types/rfp';

import { CARD, Section, TextList } from './detail-parts';
import { Badge } from './status-badge';

function Check({ row }: { row: CheckRow }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="flex flex-wrap items-center gap-2 text-sm font-medium text-ink">
        {row.label}
        <Badge copy={row.pass ? { label: 'Pasa', tone: 'success' } : { label: 'No pasa', tone: 'danger' }} />
      </dt>
      <dd className="flex flex-col gap-1 break-words text-sm text-ink-muted">
        <p>{row.detail}</p>
        {row.problems.length > 0 && <TextList items={row.problems} />}
      </dd>
    </div>
  );
}

/** Con el límite agotado: qué es el texto de debajo y qué queda por resolver. */
function ReviewNotice({ evaluation }: { evaluation: SectionEvaluation | null }) {
  return (
    <div role="note" className="flex flex-col gap-2 rounded-control bg-warning-surface p-3 text-sm">
      <p className="font-semibold text-warning-ink">Borrador provisional: necesita revisión humana</p>
      <p className="text-ink">Se han agotado las correcciones automáticas y todavía no pasa la evaluación.</p>
      {evaluation !== null && <TextList items={reviewReasons(evaluation)} />}
    </div>
  );
}

function progressText(draft: SectionDraft): string | null {
  if (draft.section_status === 'evaluating') return 'Los evaluadores están revisando este borrador.';
  if (draft.section_status !== 'generating') return null;
  return draft.content === null
    ? 'Escribiendo el primer borrador.'
    : 'Escribiendo otra versión con las correcciones. Mientras tanto, se ve la anterior y su evaluación.';
}

function DraftCard({ section, draft }: { section: RfpDepartmentSection; draft: SectionDraft }) {
  const headingId = `rfp-draft-${section.department_id}`;
  const progress = progressText(draft);
  return (
    <article aria-labelledby={headingId} className={CARD}>
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 id={headingId} className="text-sm font-semibold text-ink">
            {section.name}
          </h3>
          <Badge copy={sectionCopy(draft.section_status)} />
        </div>
        <p className="text-sm text-ink-muted">
          Responsable: <span className="font-medium text-ink">{section.owner}</span> · {iterationCopy(draft)}
        </p>
      </header>
      {draft.section_status === 'needs_human_review' && <ReviewNotice evaluation={draft.evaluation} />}
      {progress !== null && <p className="text-sm text-ink-muted">{progress}</p>}
      {draft.content !== null && (
        <p className="max-w-prose whitespace-pre-line break-words text-sm leading-relaxed text-ink">{draft.content}</p>
      )}
      {draft.evaluation !== null && (
        <div className="flex flex-col gap-3 border-t border-border pt-3">
          <h4 className="text-xs font-medium text-ink-muted">Evaluación</h4>
          <dl className="flex flex-col gap-3">
            {evaluationRows(draft.evaluation).map((row) => (
              <Check key={row.label} row={row} />
            ))}
          </dl>
        </div>
      )}
    </article>
  );
}

export function ResponseDrafts({ sections, run }: { sections: readonly RfpDepartmentSection[]; run: RfpRun | null }) {
  const started = sections.flatMap((section) => (section.draft === null ? [] : [{ section, draft: section.draft }]));
  if (started.length === 0) return null;
  return (
    <Section id="rfp-drafts" title="Borradores de la respuesta">
      <div className="grid items-start gap-4 lg:grid-cols-2">
        {started.map(({ section, draft }) => (
          <DraftCard key={section.department_id} section={section} draft={draft} />
        ))}
      </div>
      {run !== null && (
        <p className="text-xs text-ink-muted">
          Última ejecución: {formatSeconds(run.duration_ms)} · consultas al asistente: {run.llm_calls}
        </p>
      )}
    </Section>
  );
}
