import { statusCopy, type StatusCopy, type StatusTone, type TicketProgress } from '@/lib/rfp-format';

const TONE_CLASSES: Record<StatusTone, string> = {
  info: 'border-info-ink/30 bg-info-surface text-info-ink',
  success: 'border-success-ink/30 bg-success-surface text-success-ink',
  neutral: 'border-border bg-canvas text-ink-muted',
  warning: 'border-warning-ink/30 bg-warning-surface text-warning-ink',
  danger: 'border-danger-ink/30 bg-danger-surface text-danger-ink',
};

/** El estado se lee en el texto; el color solo acompaña. */
export function Badge({ copy }: { copy: StatusCopy }) {
  return (
    <span className={`inline-block whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium ${TONE_CLASSES[copy.tone]}`}>
      {copy.label}
    </span>
  );
}

export function StatusBadge({ ticket }: { ticket: TicketProgress }) {
  return <Badge copy={statusCopy(ticket)} />;
}
