import Link from 'next/link';
import { useRef, useState, type FormEvent } from 'react';

import { Button } from '@/components/ui/button';
import type { UploadState } from '@/hooks/use-rfp-inbox';
import { rfpErrorCopy } from '@/lib/rfp-format';
import { rfpTicketHref } from '@/lib/rfp-routes';

export interface UploadFormProps {
  upload: UploadState;
  onUpload: (files: readonly File[]) => void;
}

// Solo se toman referencias a los archivos: su contenido nunca se lee aquí.
export function UploadForm({ upload, onUpload }: UploadFormProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<readonly File[]>([]);
  const isUploading = upload.uploading !== null;

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (files.length === 0 || isUploading) return;
    onUpload(files);
    setFiles([]);
    if (inputRef.current !== null) inputRef.current.value = '';
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4">
      <label htmlFor="rfp-file" className="text-sm font-medium text-ink">
        Solicitud de propuesta (PDF)
      </label>
      <input
        ref={inputRef}
        id="rfp-file"
        name="file"
        type="file"
        accept=".pdf,application/pdf"
        multiple
        disabled={isUploading}
        onChange={(event) => setFiles([...(event.target.files ?? [])])}
        aria-describedby="rfp-file-help"
        className="block w-full text-sm text-ink-muted file:mr-3 file:rounded-control file:border file:border-border file:bg-surface file:px-3 file:py-2 file:text-sm file:font-medium file:text-ink hover:file:bg-canvas focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand disabled:opacity-60"
      />
      <p id="rfp-file-help" className="text-xs text-ink-muted">
        Puedes elegir varios. Solo PDF con texto, de 1 MB como máximo. El análisis tarda alrededor de medio minuto y sigue
        aunque salgas de la página.
      </p>
      <div>
        <Button type="submit" disabled={files.length === 0} isLoading={isUploading}>
          {isUploading ? 'Subiendo…' : 'Subir y analizar'}
        </Button>
      </div>
      <ul aria-live="polite" className="flex flex-col gap-1 text-sm">
        {upload.results.map((result, index) => (
          <li key={`${index}-${result.filename}`} className="break-words">
            {result.error === null && result.ticketId !== null ? (
              <span className="text-success-ink">
                Recibido:{' '}
                <Link href={rfpTicketHref(result.ticketId)} className="underline">
                  {result.filename}
                </Link>
              </span>
            ) : (
              <span className="text-danger-ink">
                {result.filename}: {result.error === null ? '' : `${rfpErrorCopy(result.error).title}. ${rfpErrorCopy(result.error).body}`}
              </span>
            )}
          </li>
        ))}
      </ul>
    </form>
  );
}
