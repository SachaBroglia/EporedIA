"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import type { CatalogDocument } from "../lib/archive-catalog-contract";
import { parseAnswer, type ArchiveAnswer, type AskInput } from "../lib/archive-ask-contract";
import { CONTEXT_HEADER } from "../lib/business-contract";
import { useBusinessAccess } from "./business-context";

const labels = {
  it: {
    title: "Chiedi all’IA", primary: "Documento da consultare", compare: "Confronta con",
    choose: "Seleziona un documento", none: "Nessun secondo documento", version: "Versione",
    question: "Domanda", send: "Invia domanda", busy: "Analisi in corso…", cancel: "Annulla",
    failed: "Analisi non disponibile. Riprova o verifica la configurazione con l’amministratore.",
    sources: "Fonti", page: "Pagina", partial: "Le fonti coprono solo uno dei due documenti.",
    check: "Verifica la risposta nelle pagine citate.", clear: "Cancella risposta",
  },
  en: {
    title: "Ask AI", primary: "Document to review", compare: "Compare with",
    choose: "Choose a document", none: "No second document", version: "Version",
    question: "Question", send: "Ask question", busy: "Analyzing…", cancel: "Cancel",
    failed: "Analysis unavailable. Try again or check the configuration with your administrator.",
    sources: "Sources", page: "Page", partial: "The sources cover only one of the two documents.",
    check: "Check the answer against the cited pages.", clear: "Clear answer",
  },
} as const;

export default function ArchiveAsk({ locale, documents }: {
  locale: keyof typeof labels; documents: CatalogDocument[];
}) {
  const t = labels[locale];
  const access = useBusinessAccess();
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const [question, setQuestion] = useState("");
  const [reply, setReply] = useState<ArchiveAnswer | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => { pending.current?.abort(); }, []);

  function reset() {
    pending.current?.abort();
    pending.current = null;
    setBusy(false);
    setFailed(false);
    setReply(null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!access?.companyId || !access.canAskArchive || !first || !question.trim() || pending.current) return;
    const selected = [first, second].filter(Boolean).map((id) => documents.find((d) => d.version_id === id));
    const input: AskInput = { language: locale, question: question.trim(),
      documents: selected.flatMap((d) => d ? [{ document_id: d.document_id, version_id: d.version_id }] : []) };
    if (input.documents.length !== selected.length) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setFailed(false);
    setReply(null);
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(325000)]);
    try {
      const response = await fetch("/api/archive/ask", {
        method: "POST", cache: "no-store", credentials: "same-origin", redirect: "error", signal,
        headers: { "Content-Type": "application/json", [CONTEXT_HEADER]: access.context },
        body: JSON.stringify(input),
      });
      signal.throwIfAborted();
      if (response.status === 401 || response.status === 403) {
        setQuestion("");
        access.denied(response.status);
        return;
      }
      const result = response.ok ? parseAnswer(await response.json(), input) : null;
      signal.throwIfAborted();
      if (!result || result.company_id !== access.companyId) throw new Error("Invalid answer");
      setReply(result);
    } catch {
      if (!controller.signal.aborted) setFailed(true);
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        if (!controller.signal.aborted) setBusy(false);
      }
    }
  }

  if (!access?.canAskArchive || !access.companyId) return null;
  const field = "mt-1 block w-full min-w-0 rounded-lg border border-slate-300 bg-white p-2.5 text-slate-900";
  const option = (row: CatalogDocument, i: number) => (
    <option key={row.version_id} value={row.version_id}>
      {i + 1}. {row.title} · {row.original_filename} · {t.version} {row.version_number}
    </option>
  );
  return <section className="space-y-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
    <h3 className="text-lg font-semibold text-slate-900">{t.title}</h3>
    <form onSubmit={submit} className="space-y-3">
      <div className="grid gap-3 md:grid-cols-2">
        <label className="min-w-0 font-medium">{t.primary}
          <select className={field} required value={first} onChange={(e) => {
            reset(); setFirst(e.target.value); setSecond(""); setQuestion("");
          }}>
            <option value="">{t.choose}</option>
            {documents.map(option)}
          </select>
        </label>
        {documents.length > 1 && <label className="min-w-0 font-medium">{t.compare}
          <select className={field} value={second} disabled={!first} onChange={(e) => {
            reset(); setSecond(e.target.value);
          }}>
            <option value="">{t.none}</option>
            {documents.map((row, i) => row.version_id === first ? null : option(row, i))}
          </select>
        </label>}
      </div>
      <label className="block font-medium">{t.question}
        <textarea required rows={3} className={field} value={question} maxLength={2000}
          disabled={!first} onChange={(e) => { reset(); setQuestion(e.target.value); }} />
      </label>
      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" className="min-h-11 rounded-lg bg-teal-800 px-4 py-2 font-medium text-white disabled:opacity-50"
          disabled={!first || !question.trim() || busy}>{t.send}</button>
        {busy && <><span role="status">{t.busy}</span>
          <button type="button" className="underline" onClick={reset}>{t.cancel}</button></>}
      </div>
    </form>
    {failed && <p role="alert" className="text-red-700">{t.failed}</p>}
    {reply && <div className="space-y-3 break-words rounded-lg bg-white p-4">
      <p role="status" className="whitespace-pre-wrap">{reply.answer}</p>
      {!!reply.citations.length && <>
        {reply.documents.length > new Set(reply.citations.map((c) => c.version_id)).size &&
          <p className="text-amber-900">{t.partial}</p>}
        <h4 className="font-semibold">{t.sources}</h4>
        {reply.citations.map((citation, index) => {
          const row = documents.find((d) => d.version_id === citation.version_id);
          return <details key={index}>
            <summary className="cursor-pointer text-teal-800">
              {citation.source_id} · <bdi>{row?.title} · {row?.original_filename}</bdi> · {t.version} {row?.version_number} · {t.page} {citation.page_number}
            </summary>
            <blockquote className="mt-2 whitespace-pre-wrap border-l-2 border-teal-600 pl-3">{citation.text}</blockquote>
          </details>;
        })}
        <p className="text-xs text-slate-600">{t.check}</p>
      </>}
      <button type="button" className="underline" onClick={() => { reset(); setQuestion(""); }}>{t.clear}</button>
    </div>}
  </section>;
}
