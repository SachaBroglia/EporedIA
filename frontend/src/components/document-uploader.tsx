// Imported by the client component that manages the document question form.
import { useId, useRef, useState } from "react";
import type { ChangeEvent, DragEvent } from "react";

import type { Dictionary, Locale } from "@/i18n";

type Labels = Dictionary["documents"];

type DocumentUploaderProps = {
  locale: Locale;
  labels: Labels;
  files: File[];
  onFilesChange: (files: File[]) => void;
  disabled?: boolean;
};

// Mirror the limits of /api/rag/ask. The server validates every upload again.
const MIB = 1024 * 1024;
const MAX_FILES = 10;
const MAX_FILE_SIZE = 10 * MIB;
const MAX_TOTAL_SIZE = 25 * MIB;

function fileKey(file: File) {
  return JSON.stringify([file.name, file.size, file.lastModified]);
}

function validateSelection(files: File[]): keyof Labels["errors"] | null {
  if (files.length > MAX_FILES) return "TOO_MANY_FILES";

  const seen = new Set<string>();
  let total = 0;

  for (const file of files) {
    if (!file.size) return "INVALID_FILE";
    if (!/\.(pdf|jpe?g|png)$/i.test(file.name)) return "UNSUPPORTED_FORMAT";

    total += file.size;
    if (file.size > MAX_FILE_SIZE || total > MAX_TOTAL_SIZE) {
      return "UPLOAD_TOO_LARGE";
    }

    // Catch repeat selections. FastAPI checks duplicates by content.
    const key = fileKey(file);
    if (seen.has(key)) return "DUPLICATE_FILE";
    seen.add(key);
  }

  return null;
}

function formatSize(bytes: number, locale: Locale) {
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
  if (bytes < 1024) return `${format.format(bytes)} B`;
  if (bytes < MIB) return `${format.format(bytes / 1024)} KiB`;
  return `${format.format(bytes / MIB)} MiB`;
}

export default function DocumentUploader({
  locale,
  labels,
  files,
  onFilesChange,
  disabled = false,
}: DocumentUploaderProps) {
  const picker = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);
  const hintId = useId();
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<keyof Labels["errors"] | null>(null);
  const total = files.reduce((sum, file) => sum + file.size, 0);

  function updateFiles(next: File[]) {
    if (disabled) return;

    // Reject the whole new batch and keep the previous selection on error.
    const issue = validateSelection(next);
    setError(issue);
    if (!issue) onFilesChange(next);
  }

  function handleSelect(event: ChangeEvent<HTMLInputElement>) {
    const added = Array.from(event.currentTarget.files ?? []);
    event.currentTarget.value = "";
    if (added.length) updateFiles([...files, ...added]);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    if (disabled) return;
    const added = Array.from(event.dataTransfer.files);
    if (added.length) updateFiles([...files, ...added]);
  }

  return (
    <section className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <h2 className="text-xl font-semibold text-slate-900">
        {labels.uploadTitle}
      </h2>

      <input
        ref={picker}
        hidden
        type="file"
        accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
        multiple
        disabled={disabled}
        onChange={handleSelect}
      />
      <input
        ref={camera}
        hidden
        type="file"
        accept="image/jpeg,image/png"
        capture="environment"
        disabled={disabled}
        onChange={handleSelect}
      />

      <div
        onDragOver={(event) => {
          event.preventDefault();
          if (!disabled && event.dataTransfer.types.includes("Files")) {
            event.dataTransfer.dropEffect = "copy";
            setDragging(true);
          }
        }}
        onDragLeave={(event) => {
          const next = event.relatedTarget;
          if (!(next instanceof Node) || !event.currentTarget.contains(next)) {
            setDragging(false);
          }
        }}
        onDrop={handleDrop}
        className={`mt-4 rounded-xl border-2 border-dashed px-4 py-6 text-center transition-colors ${
          dragging && !disabled
            ? "border-teal-600 bg-teal-50"
            : "border-slate-300 bg-slate-50"
        }`}
      >
        <p className="hidden font-semibold text-slate-900 [@media(hover:hover)]:block">
          {dragging ? labels.dropActive : labels.dropzone}
        </p>

        <div className="flex flex-wrap justify-center gap-3 [@media(hover:hover)]:mt-4">
          <button
            type="button"
            disabled={disabled}
            aria-describedby={hintId}
            onClick={() => picker.current?.click()}
            className="min-h-11 rounded-lg bg-[#10243c] px-5 py-2 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
          >
            {labels.selectFiles}
          </button>
          <button
            type="button"
            disabled={disabled}
            aria-describedby={hintId}
            onClick={() => camera.current?.click()}
            className="hidden min-h-11 rounded-lg border border-slate-300 bg-white px-5 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-100 disabled:opacity-50 [@media(any-pointer:coarse)]:block"
          >
            {labels.takePhoto}
          </button>
        </div>

        <div id={hintId} className="mt-4 text-sm leading-6 text-slate-600">
          <p>{labels.formats}</p>
          <p>{labels.limits}</p>
        </div>
      </div>

      {error && (
        <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-800">
          {labels.errors[error]}
        </p>
      )}

      <div className="mt-5 flex flex-wrap items-center justify-between gap-2">
        <h3 aria-live="polite" className="text-sm font-semibold text-slate-800">
          {labels.selectedFiles} ({files.length}/{MAX_FILES})
        </h3>
        {files.length > 0 && (
          <button
            type="button"
            disabled={disabled}
            onClick={() => updateFiles([])}
            className="min-h-11 text-sm font-medium text-teal-800 hover:underline disabled:opacity-50"
          >
            {labels.clearFiles}
          </button>
        )}
      </div>

      {files.length === 0 ? (
        <p className="mt-2 text-sm text-slate-500">{labels.noFiles}</p>
      ) : (
        <>
          <ul className="mt-2 divide-y divide-slate-200 border-y border-slate-200">
            {files.map((file, index) => {
              const removeLabel = labels.removeFile.replace("{filename}", () => file.name);

              return (
                <li key={fileKey(file)} className="flex items-center gap-3 py-2">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-slate-900 [overflow-wrap:anywhere]">
                      <bdi>{file.name}</bdi>
                    </p>
                    <p className="mt-1 text-xs text-slate-600">
                      {formatSize(file.size, locale)}
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={disabled}
                    aria-label={removeLabel}
                    title={removeLabel}
                    onClick={() => updateFiles(files.filter((_, i) => i !== index))}
                    className="size-11 shrink-0 rounded-lg text-2xl text-slate-600 hover:bg-red-50 hover:text-red-800 disabled:opacity-50"
                  >
                    <span aria-hidden="true">×</span>
                  </button>
                </li>
              );
            })}
          </ul>
          <p className="mt-3 flex justify-between gap-2 text-sm text-slate-700">
            <span>{labels.totalSize}</span>
            <span className="font-medium tabular-nums">{formatSize(total, locale)}</span>
          </p>
        </>
      )}

      <p className="mt-4 text-xs leading-5 text-slate-600">{labels.privacyNotice}</p>
    </section>
  );
}
