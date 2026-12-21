"use client";

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { CONTEXT_HEADER } from "../lib/business-contract";
import {
  CATALOG_PAGE_SIZE, parseCatalogPage, type CatalogCursor, type CatalogPage,
} from "../lib/archive-catalog-contract";
import ArchiveAsk from "./archive-ask";
import ArchiveDownload from "./archive-download";
import { catalogLabels } from "./archive-catalog-labels";
import { useBusinessAccess } from "./business-context";

type Locale = keyof typeof catalogLabels;
type Filters = { search: string; category: string; date_from: string; date_to: string };
type Query = { filters: Filters; before: CatalogCursor | null; trail: (CatalogCursor | null)[] };
type Result = {
  query: Query; context: string; company: string;
  page: CatalogPage | null;
};
const emptyFilters: Filters = { search: "", category: "", date_from: "", date_to: "" };
const categories = ["invoice", "contract", "receipt", "other"] as const;

function initialQuery(filters: Filters = emptyFilters): Query {
  return { filters, before: null, trail: [] };
}

function localizedDate(date: string | null, locale: Locale) {
  return date ? new Intl.DateTimeFormat(locale, { timeZone: "UTC", dateStyle: "medium" })
    .format(new Date(date + "T00:00:00Z")) : catalogLabels[locale].undated;
}

function localizedSize(size: number, locale: Locale) {
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  if (size >= 1024 * 1024) return format.format(size / (1024 * 1024)) + " MB";
  if (size >= 1024) return format.format(size / 1024) + " KB";
  return format.format(size) + " B";
}

export default function ArchiveCatalog({ locale }: { locale: Locale }) {
  const t = catalogLabels[locale];
  const access = useBusinessAccess();
  const [draft, setDraft] = useState<Filters>(emptyFilters);
  const [query, setQuery] = useState<Query>(() => initialQuery());
  const [result, setResult] = useState<Result | null>(null);
  const [invalid, setInvalid] = useState(false);

  useEffect(() => {
    if (!access?.companyId) return;
    const company = access.companyId;
    const context = access.context;
    const controller = new AbortController();
    const filters = query.filters;
    async function read() {
      try {
        const response = await fetch("/api/archive/list", {
          method: "POST", cache: "no-store", credentials: "same-origin",
          headers: { "Content-Type": "application/json", [CONTEXT_HEADER]: context },
          body: JSON.stringify({
            search: filters.search, ...(filters.category ? { category: filters.category } : {}),
            ...(filters.date_from ? { date_from: filters.date_from } : {}),
            ...(filters.date_to ? { date_to: filters.date_to } : {}),
            limit: CATALOG_PAGE_SIZE, before: query.before,
          }),
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]),
        });
        if (controller.signal.aborted) return;
        if (response.status === 401 || response.status === 403) {
          access?.denied(response.status); return;
        }
        const data = response.ok ? parseCatalogPage(await response.json()) : null;
        if (controller.signal.aborted) return;
        setResult({ query, context, company,
          page: data && data.company_id === company && data.documents.length <= CATALOG_PAGE_SIZE ? data : null });
      } catch {
        if (!controller.signal.aborted) setResult({ query, context, company, page: null });
      }
    }
    void read();
    return () => controller.abort();
  }, [access, query]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (draft.date_from && draft.date_to && draft.date_from > draft.date_to) {
      setInvalid(true); return;
    }
    setInvalid(false);
    setQuery(initialQuery({ ...draft, search: draft.search.trim() }));
  }

  function change(key: keyof Filters, value: string) {
    setDraft((old) => ({ ...old, [key]: value }));
    setInvalid(false);
  }

  // Never reuse a previous page for a different filter, cursor or business context.
  const current = result && result.query === query && result.context === access?.context &&
    result.company === access?.companyId ? result : null;
  const page = current?.page;
  const field = "mt-1 block w-full min-w-0 rounded-lg border border-slate-300 bg-white p-2.5 text-slate-900";
  const secondary = "min-h-11 rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 disabled:opacity-40";
  if (!access?.companyId) return null;

  return (
    <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold text-slate-900">{t.catalog}</h2>
        <button type="button" className={secondary}
          onClick={() => setQuery(initialQuery(query.filters))}>{t.refresh}</button>
      </div>
      <form onSubmit={submit} className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-sm font-medium text-slate-700">
            {t.search}
            <input type="search" className={field} maxLength={120} value={draft.search}
              onChange={(event) => change("search", event.target.value)} />
          </label>
          <label className="text-sm font-medium text-slate-700">
            {t.category}
            <select className={field} value={draft.category}
              onChange={(event) => change("category", event.target.value)}>
              <option value="">{t.all}</option>
              {categories.map((category) => <option key={category} value={category}>{t[category]}</option>)}
            </select>
          </label>
          <label className="text-sm font-medium text-slate-700">
            {t.from}
            <input type="date" className={field} value={draft.date_from}
              onChange={(event) => change("date_from", event.target.value)} />
          </label>
          <label className="text-sm font-medium text-slate-700">
            {t.to}
            <input type="date" className={field} value={draft.date_to}
              onChange={(event) => change("date_to", event.target.value)} />
          </label>
        </div>
        {invalid && <p role="alert" className="text-sm text-red-700">{t.invalid}</p>}
        <div className="flex flex-wrap gap-2">
          <button type="submit" className="min-h-11 rounded-lg bg-[#10243c] px-4 py-2 text-sm font-medium text-white">{t.apply}</button>
          <button type="button" className={secondary} onClick={() => {
            setDraft(emptyFilters); setInvalid(false); setQuery(initialQuery());
          }}>{t.clear}</button>
        </div>
      </form>
      {!current ? <p role="status" className="py-5 text-sm text-slate-600">{t.loading}</p>
        : !page ? <p role="alert" className="py-5 text-sm text-red-700">{t.failed}</p>
        : page.documents.length === 0 ? <p role="status" className="py-5 text-sm text-slate-600">{t.none}</p>
        : <div className="overflow-x-auto rounded-lg border border-slate-200">
          <table aria-label={t.catalog} className="w-full min-w-[640px] text-left text-sm">
            <thead className="bg-slate-50 text-slate-600">
              <tr>{[t.title, t.category, t.date, t.scope, t.version, t.size, ...(access.canDownloadArchive ? [t.actions] : [])].map((heading) =>
                <th scope="col" key={heading} className="px-3 py-3 font-medium">{heading}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {page.documents.map((row) => <tr key={access.context + ":" + row.version_id}>
                <td className="max-w-72 px-3 py-3">
                  <div className="break-all font-medium text-slate-900">{row.title}</div>
                  <div className="break-all text-xs text-slate-500">{row.original_filename}</div>
                </td>
                <td className="px-3 py-3 text-slate-700">
                  {categories.includes(row.category as typeof categories[number])
                    ? t[row.category as typeof categories[number]] : row.category}
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-slate-700">{localizedDate(row.document_date, locale)}</td>
                <td className="px-3 py-3 text-slate-700">{row.site_id ? t.site : t.company}</td>
                <td className="px-3 py-3 text-slate-700">{row.version_number}</td>
                <td className="whitespace-nowrap px-3 py-3 text-slate-700">{localizedSize(row.byte_size, locale)}</td>
                {access.canDownloadArchive && <td className="px-3 py-3"><ArchiveDownload locale={locale} row={row} /></td>}
              </tr>)}
            </tbody>
          </table>
        </div>}
      {access.canAskArchive && page && page.documents.length > 0 && (
        <ArchiveAsk key={access.context + ":" + page.documents.map((row) => row.version_id).join(",")}
          locale={locale} documents={page.documents} />
      )}
      {page && (page.next_cursor || query.trail.length > 0) && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button type="button" className={secondary} disabled={!query.trail.length} onClick={() => {
            setQuery((old) => ({ ...old, before: old.trail.at(-1) ?? null, trail: old.trail.slice(0, -1) }));
          }}>{t.previous}</button>
          <p className="text-sm text-slate-600">{t.page} {query.trail.length + 1}</p>
          <button type="button" className={secondary} disabled={!page.next_cursor} onClick={() => {
            if (page.next_cursor) setQuery((old) => ({
              ...old, before: page.next_cursor, trail: [...old.trail, old.before],
            }));
          }}>{t.next}</button>
        </div>
      )}
      <p className="text-xs text-slate-500">{t.notice}</p>
    </section>
  );
}
