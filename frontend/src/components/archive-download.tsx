"use client";

import { useEffect, useRef, useState } from "react";
import { CONTEXT_HEADER } from "../lib/business-contract";
import type { CatalogDocument } from "../lib/archive-catalog-contract";
import {
  DOCUMENT_HEADER, VERSION_HEADER, downloadHeaders, originalDownloadName, readDownload,
} from "../lib/archive-download-contract";
import { catalogLabels } from "./archive-catalog-labels";
import { useBusinessAccess } from "./business-context";

export default function ArchiveDownload({ locale, row }: {
  locale: keyof typeof catalogLabels; row: CatalogDocument;
}) {
  const t = catalogLabels[locale];
  const access = useBusinessAccess();
  const active = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => () => active.current?.abort(), []);

  async function download() {
    if (!access?.companyId || !access.canDownloadArchive || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setFailed(false);
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(35000)]);
    try {
      const response = await fetch("/api/archive/download", {
        method: "POST", cache: "no-store", credentials: "same-origin", signal,
        headers: { [CONTEXT_HEADER]: access.context,
          [DOCUMENT_HEADER]: row.document_id, [VERSION_HEADER]: row.version_id },
      });
      signal.throwIfAborted();
      if (response.status === 401 || response.status === 403) {
        setFailed(true);
        access.denied(response.status);
        return;
      }
      const info = downloadHeaders(response, row.document_id, row.version_id);
      const extension = ({ "application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png" } as Record<string, string>)[row.content_type];
      if (!info || info.company !== access.companyId || info.size !== row.byte_size ||
          !extension || !info.filename.endsWith("." + extension)) {
        void response.body?.cancel().catch(() => undefined);
        throw new Error("Invalid attachment");
      }
      const data = await readDownload(response, info.size, signal);
      signal.throwIfAborted();
      const url = URL.createObjectURL(new Blob([data], { type: "application/octet-stream" }));
      const anchor = document.createElement("a");
      try {
        anchor.href = url;
        anchor.download = originalDownloadName(row.original_filename, info.filename);
        document.body.appendChild(anchor);
        anchor.click();
      } finally {
        anchor.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch {
      if (!controller.signal.aborted) setFailed(true);
    } finally {
      if (active.current === controller) {
        active.current = null;
        if (!controller.signal.aborted) setBusy(false);
      }
    }
  }

  return <div className="space-y-1">
    <button type="button" disabled={busy} onClick={() => void download()}
      aria-label={t.download + ": " + row.original_filename}
      className="min-h-11 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 disabled:opacity-40">
      {busy ? t.downloading : t.download}
    </button>
    {failed && <p role="alert" className="text-xs text-red-700">{t.downloadFailed}</p>}
  </div>;
}
