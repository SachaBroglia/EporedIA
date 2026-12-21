"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  ARCHIVE_MAX_BYTES, ARCHIVE_REQUEST_HEADER, CONTEXT_HEADER, parseArchiveReceipt,
} from "../lib/business-contract";
import { useBusinessAccess } from "./business-context";
import { archiveLabels } from "./archive-labels";

const categories = ["invoice", "contract", "receipt", "other"] as const;
const formats: Record<string, string> = {
  pdf: "application/pdf", jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png",
};

type Result = "invalid" | "tooLarge" | "unsupported" | "rejected" | "uncertain" | "success";
type Locale = keyof typeof archiveLabels;

async function encodeFile(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  const parts: string[] = [];
  for (let i = 0; i < bytes.length; i += 32768) {
    parts.push(String.fromCharCode(...bytes.subarray(i, i + 32768)));
  }
  return btoa(parts.join(""));
}

export default function ArchiveUpload({ locale, onSaved }: { locale: Locale; onSaved?: () => void }) {
  const t = archiveLabels[locale];
  const access = useBusinessAccess();
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState<string>("invoice");
  const [date, setDate] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [locked, setLocked] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const attempt = useRef<string | null>(null);
  const running = useRef<AbortController | null>(null);
  useEffect(() => () => { running.current?.abort(); }, []);

  function reset() {
    // Explicitly acknowledge an uncertain prior save before abandoning its ID.
    if (result === "uncertain" && !window.confirm(t.resetWarning)) return;
    attempt.current = null;
    setTitle(""); setCategory("invoice"); setDate(""); setFile(null);
    if (input.current) input.current.value = "";
    setLocked(false); setResult(null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (running.current || !access?.companyId || result === "success") return;
    if (!title.trim() || !file || file.size === 0) { setResult("invalid"); return; }
    if (file.size > ARCHIVE_MAX_BYTES) { setResult("tooLarge"); return; }
    const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
    const media = Object.hasOwn(formats, extension) ? formats[extension] : undefined;
    if (!media || !file.name.includes(".") || (file.type && media !== file.type)) {
      setResult("unsupported"); return;
    }
    const controller = new AbortController();
    running.current = controller;
    setBusy(true); setLocked(true); setResult(null);
    try {
      const wasRetry = attempt.current !== null;
      const requestId = attempt.current ?? crypto.randomUUID();
      attempt.current = requestId;
      const content = await encodeFile(file);
      if (controller.signal.aborted) return;
      const response = await fetch("/api/archive/upload", {
        method: "POST", cache: "no-store", credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          [CONTEXT_HEADER]: access.context,
          [ARCHIVE_REQUEST_HEADER]: requestId,
        },
        body: JSON.stringify({
          title: title.trim(), category, original_filename: file.name,
          content_type: media, content, ...(date ? { document_date: date } : {}),
        }),
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(120000)]),
      });
      if (controller.signal.aborted) return;
      if (response.status === 401 || response.status === 403) {
        access.denied(response.status); return;
      }
      if ([400, 413, 415, 422].includes(response.status)) {
        if (wasRetry) { setResult("uncertain"); return; }
        attempt.current = null;
        setLocked(false);
        setResult(response.status === 413 ? "tooLarge" :
          response.status === 415 || response.status === 422 ? "unsupported" : "rejected");
        return;
      }
      if (!response.ok) { setResult("uncertain"); return; }
      const receipt = parseArchiveReceipt(await response.json(), requestId);
      if (controller.signal.aborted) return;
      if (!receipt || receipt.company_id !== access.companyId || receipt.byte_size !== file.size) {
        setResult("uncertain"); return;
      }
      setResult("success");
      onSaved?.();
    } catch {
      if (!controller.signal.aborted) setResult("uncertain");
    } finally {
      if (running.current === controller) running.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  if (!access?.companyId) return null;
  const field = "mt-2 block w-full min-w-0 rounded-lg border border-slate-300 bg-white p-3 text-slate-900 disabled:bg-slate-100";
  return (
    <section className="max-w-3xl space-y-4">
      <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">{t.warning}</p>
      <form onSubmit={submit} className="space-y-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:p-7">
        <fieldset disabled={busy || locked} className="space-y-4">
          <label className="block text-sm font-medium text-slate-700">
            {t.name}
            <input className={field} required maxLength={200} value={title}
              onChange={(event) => { setTitle(event.target.value); setResult(null); }} />
          </label>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-sm font-medium text-slate-700">
              {t.category}
              <select className={field} value={category}
                onChange={(event) => { setCategory(event.target.value); setResult(null); }}>
                {categories.map((item) => <option key={item} value={item}>{t[item]}</option>)}
              </select>
            </label>
            <label className="block text-sm font-medium text-slate-700">
              {t.date}
              <input className={field} type="date" value={date}
                onChange={(event) => { setDate(event.target.value); setResult(null); }} />
            </label>
          </div>
          <label className="block text-sm font-medium text-slate-700">
            {t.file}
            <input ref={input} className={field} type="file" accept=".pdf,.jpeg,.jpg,.png"
              onChange={(event) => { setFile(event.target.files?.[0] ?? null); setResult(null); }} />
          </label>
          <p className="text-sm text-slate-500">{t.limits}</p>
        </fieldset>
        {result && <p role={result === "success" ? "status" : "alert"}
          className={result === "success" ? "text-sm font-medium text-teal-800" : "text-sm font-medium text-red-700"}>
          {t[result]}
        </p>}
        <div className="flex flex-wrap gap-3">
          {result !== "success" && <button type="submit" disabled={busy}
            className="min-h-11 rounded-lg bg-[#10243c] px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
            {busy ? t.uploading : result === "uncertain" ? t.retry : t.upload}
          </button>}
          {locked && !busy && <button type="button" onClick={reset}
            className="min-h-11 rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-800">
            {t.reset}
          </button>}
        </div>
      </form>
    </section>
  );
}
