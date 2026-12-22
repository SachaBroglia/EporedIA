"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { parseActivity, type ActivityEvent } from "../lib/activity-contract";
import { CONTEXT_HEADER } from "../lib/business-contract";
import { activityLabels } from "./activity-labels";
import { useBusinessAccess } from "./business-context";
import styles from "./activity.module.css";

type Locale = keyof typeof activityLabels;
type Result = ActivityEvent[] | "loading" | "limited" | "error";
type Filter = "all" | "success" | "denied";

const paths = {
  refresh: "M20 11a8 8 0 1 0-2 6M20 4v7h-7",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6",
  more: "m6 9 6 6 6-6", success: "m5 12 4 4L19 6", denied: "m6 6 12 12M6 18 18 6",
  archive: "M3 4h18v5H3zM5 9v11h14V9M10 13h4",
  assistant: "M4 4h16v13H9l-5 4zM8 9h8M8 13h5",
  company: "M4 21V4h11v17M15 11h5v10M8 8h3M8 12h3M8 16h3M2 21h20",
  file: "M5 3h9l5 5v13H5zM13 3v6h6M9 13h6M9 17h4",
};

function Icon({ name }: { name: keyof typeof paths }) {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={paths[name]} />
  </svg>;
}

export default function ActivityPanel({ locale }: { locale: Locale }) {
  const access = useBusinessAccess();
  const [visible, setVisible] = useState(() => typeof document === "undefined" || document.visibilityState !== "hidden");
  useEffect(() => {
    const visibility = () => setVisible(document.visibilityState !== "hidden");
    document.addEventListener("visibilitychange", visibility);
    return () => document.removeEventListener("visibilitychange", visibility);
  }, []);
  if (!visible || !access?.companyId) return null;
  return <ActivityView key={access.context + access.companyId} locale={locale}
    company={access.companyId} name={access.companyName} context={access.context} denied={access.denied} />;
}

function ActivityView({ locale, company, name, context, denied }: {
  locale: Locale; company: string; name?: string; context: string; denied: (status: number) => void;
}) {
  const t = activityLabels[locale];
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<Result>("loading");
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);
  const onDenied = useRef(denied);
  useEffect(() => { onDenied.current = denied; }, [denied]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function read() {
      try {
        const response = await fetch("/api/audit/recent", {
          method: "POST", cache: "no-store", credentials: "same-origin", signal,
          headers: { [CONTEXT_HEADER]: context },
        });
        if (signal.aborted) return;
        if (response.status === 401 || response.status === 403) {
          setResult("error");
          onDenied.current(response.status);
          return;
        }
        if (response.status === 429) { setResult("limited"); return; }
        if (response.status !== 200) { setResult("error"); return; }
        const events = parseActivity(await response.json(), context, company);
        if (!signal.aborted) setResult(events ?? "error");
      } catch {
        if (!signal.aborted) setResult("error");
      }
    }
    // A discarded development mount must not create an extra review.
    queueMicrotask(() => { if (!signal.aborted && document.visibilityState !== "hidden") void read(); });
    return () => controller.abort();
  }, [attempt, company, context]);

  const events = Array.isArray(result) ? result : [];
  const needle = query.trim().toLowerCase();
  const shown = events.filter((row) =>
    (filter === "all" || row.outcome === filter) &&
    [t.actions[row.action], row.action, row.user_id, row.resource_id, row.site_id, row.id, row.company_id]
      .some((value) => value?.toLowerCase().includes(needle)));
  const date = new Intl.DateTimeFormat(locale === "it" ? "it-IT" : "en-GB",
    { day: "2-digit", month: "short", year: "numeric" });
  const time = new Intl.DateTimeFormat(locale === "it" ? "it-IT" : "en-GB",
    { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });

  return <section className={styles.log} aria-labelledby="activity-title">
    <header className={styles.top}>
      <div>
        <h1 id="activity-title">{t.title}</h1>
        <p>{name && <strong>{name} · </strong>}{t.recent}</p>
      </div>
      <button className={styles.refresh} disabled={result === "loading"} onClick={() => {
        setExpanded(null); setResult("loading"); setAttempt((n) => n + 1);
      }} type="button"><Icon name="refresh" />{t.refresh}</button>
    </header>
    <div className={styles.panel}>
      {typeof result === "string" ? <p role={result === "loading" ? "status" : "alert"}
        className={styles.notice}>{t[result]}</p> :
      <>
        <div className={styles.tools}>
          <div className={styles.filters} role="group" aria-label={t.outcome}>
            {(["all", "success", "denied"] as const).map((key) =>
              <button type="button" key={key} aria-pressed={key === filter} onClick={() => {
                setFilter(key); setExpanded(null);
              }}>{t[key]} <span>{key === "all" ? events.length : events.filter((e) => e.outcome === key).length}</span></button>)}
          </div>
          <label className={styles.search}><Icon name="search" />
            <input type="search" autoComplete="off" maxLength={100} aria-label={t.search}
              placeholder={t.search} value={query} onChange={(e) => {
                setQuery(e.target.value); setExpanded(null);
              }} />
          </label>
        </div>
        {!shown.length ? <div role="status" className={styles.notice}>
          {events.length ? t.none : t.empty}
          {(query || filter !== "all") && <button type="button" onClick={() => {
            setFilter("all"); setQuery("");
          }}>{t.clear}</button>}
        </div> :
        <table className={styles.table} aria-label={t.title}>
          <thead><tr>{[t.operation,t.time,t.user,t.outcome,t.details].map((label) =>
            <th key={label} scope="col">{label}</th>)}</tr></thead>
          <tbody>{shown.map((row) => {
            const open = expanded === row.id;
            const stamp = new Date(row.occurred_at);
            const action = t.actions[row.action];
            const icon = row.action.startsWith("archive.") ? "archive" :
              row.action === "company.select" ? "company" :
              row.action.startsWith("assistant.") ? "assistant" : "file";
            return <Fragment key={row.id}>
              <tr className={styles.entry}>
                <td><div className={styles.action}><span><Icon name={icon} /></span>{action}</div></td>
                <td><time dateTime={row.occurred_at}>{date.format(stamp)}<small>{time.format(stamp)}</small></time></td>
                <td><code aria-label={t.user + " " + row.user_id}>{row.user_id.slice(0,8)}</code></td>
                <td><span className={styles[row.outcome]}><Icon name={row.outcome} />
                  {row.outcome === "success" ? t.ok : t.no}</span></td>
                <td><button type="button" aria-expanded={open} aria-label={t.details + " · " + action + " · " + time.format(stamp)}
                  onClick={() => setExpanded(open ? null : row.id)}><Icon name="more" /></button></td>
              </tr>
              {open && <tr className={styles.detail}><td colSpan={5}>
                <dl>{[[t.event,row.id],[t.user,row.user_id],[t.company,row.company_id],
                  [t.site,row.site_id ?? t.scope],[t.resource,row.resource_id]].map(([label,value]) =>
                    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
              </td></tr>}
            </Fragment>;
          })}</tbody>
        </table>}
        <footer className={styles.footer}><span role="status">{t.count} · {shown.length}</span>{t.review}</footer>
      </>}
    </div>
  </section>;
}
