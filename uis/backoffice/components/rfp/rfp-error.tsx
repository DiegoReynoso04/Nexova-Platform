import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { rfpErrorCopy } from '@/lib/rfp-format';
import type { RfpUiError } from '@/types/rfp';

/** Error de una lectura, con «Reintentar» salvo que repetir no sirva. */
export function RfpError({ error, onRetry }: { error: RfpUiError; onRetry: () => void }) {
  const copy = rfpErrorCopy(error);
  const retryable = error.kind !== 'session_expired' && error.kind !== 'not_found' && error.kind !== 'config';
  return (
    <div className="flex flex-col items-start gap-2">
      <Alert variant="error" title={copy.title}>
        {copy.body}
      </Alert>
      {retryable && (
        <Button variant="secondary" onClick={onRetry}>
          Reintentar
        </Button>
      )}
    </div>
  );
}
