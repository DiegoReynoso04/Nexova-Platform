'use client';

// /knowledge: una pregunta comercial y la respuesta de la base de conocimiento de ventas (Hito 7,
// RAG; `POST /knowledge/query`). La respuesta se muestra como texto plano (`whitespace-pre-wrap`),
// nunca como HTML. Solo interactúa a través de `hooks/use-knowledge-query.ts`.

import type { FormEvent } from 'react';

import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { LoadingSpinner } from '@/components/ui/loading-spinner';
import { useKnowledgeQuery } from '@/hooks/use-knowledge-query';
import { QUESTION_MAX_LENGTH, isQuestionTooLong, knowledgeErrorCopy, loadingCopy, questionLength } from '@/lib/knowledge-format';

const CONTROL_CLASSES =
  'w-full rounded-control border bg-surface px-3 py-2 text-sm text-ink outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand disabled:opacity-60';

export function KnowledgeQueryView() {
  const { state, canAsk, elapsedSeconds, setDraft, ask, retry, cancel } = useKnowledgeQuery();
  const loading = state.status === 'loading';
  const tooLong = isQuestionTooLong(state.draft);
  const length = questionLength(state.draft);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (canAsk) ask();
  }

  const progress = loadingCopy(elapsedSeconds);
  const errorCopy = state.error === null ? null : knowledgeErrorCopy(state.error);

  return (
    <div className="flex flex-col gap-6">
      <form onSubmit={handleSubmit} className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4" noValidate>
        <label htmlFor="knowledge-question" className="text-sm font-medium text-ink">
          Pregunta
        </label>
        <textarea
          id="knowledge-question"
          rows={4}
          value={state.draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            // Ctrl/Cmd + Enter envía; Enter solo, salto de línea.
            if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && canAsk) {
              event.preventDefault();
              ask();
            }
          }}
          disabled={loading}
          placeholder="Por ejemplo: ¿cuánto cuesta un programa de formación de 8 semanas?"
          aria-invalid={tooLong || undefined}
          aria-describedby="knowledge-question-help knowledge-question-count"
          className={`${CONTROL_CLASSES} ${tooLong ? 'border-danger-ink' : 'border-border'}`}
        />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p id="knowledge-question-help" className="text-xs text-ink-muted">
            Ctrl + Enter para enviar.
          </p>
          <p
            id="knowledge-question-count"
            className={`text-xs ${tooLong ? 'font-medium text-danger-ink' : 'text-ink-muted'}`}
          >
            {length} / {QUESTION_MAX_LENGTH} caracteres{tooLong ? ': acorta la pregunta' : ''}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" disabled={!canAsk} isLoading={loading}>
            {loading ? 'Consultando…' : 'Preguntar'}
          </Button>
          {loading && (
            <Button variant="secondary" onClick={cancel}>
              Cancelar
            </Button>
          )}
        </div>
      </form>

      {/* Contenedor de altura mínima estable: la respuesta, la espera y el error ocupan el mismo hueco. */}
      <section aria-labelledby="knowledge-answer-title" className="flex min-h-32 flex-col gap-3">
        <h2 id="knowledge-answer-title" className="text-base font-semibold text-ink">
          Respuesta
        </h2>

        {state.askedQuestion !== null && (
          <p className="text-sm text-ink-muted">
            <span className="font-medium text-ink">Pregunta:</span> {state.askedQuestion}
          </p>
        )}

        {state.status === 'idle' && (
          <p className="rounded-lg border border-dashed border-border bg-surface p-4 text-sm text-ink-muted">
            Escribe una pregunta y pulsa «Preguntar». La respuesta se basa solo en la base de conocimiento de ventas y
            termina con sus fuentes.
          </p>
        )}

        {loading && (
          <div className="flex flex-col gap-2 rounded-lg border border-dashed border-border bg-surface p-4">
            <div className="flex items-center gap-3">
              <LoadingSpinner />
              <span role="status" className="text-sm text-ink">
                {progress.title}
              </span>
              <span aria-hidden="true" className="text-sm tabular-nums text-ink-muted">
                {progress.elapsed}
              </span>
            </div>
            {progress.hint !== null && <p className="text-xs text-ink-muted">{progress.hint}</p>}
          </div>
        )}

        {state.status === 'error' && errorCopy !== null && (
          <div className="flex flex-col gap-2">
            <Alert variant="error" title={errorCopy.title}>
              {errorCopy.body}
            </Alert>
            {state.error?.kind !== 'session_expired' && state.error?.kind !== 'question_invalid' && (
              <div>
                <Button variant="secondary" onClick={retry}>
                  Reintentar
                </Button>
              </div>
            )}
          </div>
        )}

        {state.status === 'success' && state.answer !== null && (
          <p className="whitespace-pre-wrap break-words rounded-lg border border-border bg-surface p-4 text-sm leading-relaxed text-ink">
            {state.answer}
          </p>
        )}
      </section>
    </div>
  );
}
