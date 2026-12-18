import { statusCopy, type StatusTone } from '@/lib/rfp-format';
import type { PipelineStatus, TicketStatus } from '@/types/rfp';

const TONE_CLASSES: Record<StatusTone, string> = {
  info: 'border-info-ink/30 bg-info-surface text-info-ink',
  success: 'border-success-ink/30 bg-success-surface text-success-ink',
  neutral: 'border-border bg-canvas text-ink-muted',
  danger: 'border-danger-ink/30 bg-danger-surface text-danger-ink',
};

/** El estado se lee en el texto; el color solo acompaña. */
export function StatusBadge({ status, pipeline }: { status: TicketStatus; pipeline: PipelineStatus }) {
  const copy = statusCopy(status, pipeline);
  return (
    <span className={`inline-block whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium ${TONE_CLASSES[copy.tone]}`}>
      {copy.label}
    </span>
  );
}
