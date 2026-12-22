"use client";

import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import {
  COMPANY_HEADER, CONTEXT_HEADER, parseCompanies, parseContext,
  allowedModule, type BusinessModule, type CompanyChoice,
} from "../lib/business-contract";

import { BusinessAccess, notifyBusinessChange } from "./business-context";

const labels = {
  it: {
    company: "Azienda attiva", choose: "Seleziona un’azienda", select: "Conferma azienda",
    loading: "Verifica dell’accesso aziendale…", refresh: "Aggiorna accesso",
    signIn: "Accedi dal tuo account", empty: "Nessuna azienda attiva associata al tuo profilo.",
    forbidden: "Accesso negato o permessi modificati. Verifica l’azienda e le autorizzazioni.",
    unavailable: "Servizio aziendale non disponibile. Riprova.",
    moduleDenied: "Non hai i permessi necessari per questo modulo.",
    demo: "Ambiente di prova — usa esclusivamente dati fittizi.",
  },
  en: {
    company: "Active company", choose: "Select a company", select: "Confirm company",
    loading: "Checking company access…", refresh: "Refresh access",
    signIn: "Sign in from your account", empty: "No active companies are associated with your profile.",
    forbidden: "Access denied or permissions changed. Check your company and permissions.",
    unavailable: "Company service unavailable. Please try again.",
    moduleDenied: "You do not have the required permissions for this module.",
    demo: "Test environment — use synthetic data only.",
  },
} as const;

export const businessLabels = labels;
type Locale = keyof typeof labels;
type State =
  | { kind: "loading" | "signIn" | "forbidden" | "unavailable" | "empty" }
  | { kind: "ready"; choices: CompanyChoice[] };

type WorkspaceState = {
  demo: boolean;
  view: State;
  choice: string;
  active?: CompanyChoice;
  setChoice: (choice: string) => void;
  select: () => Promise<void>;
  reload: () => void;
  denied: (status: number) => void;
};

const WorkspaceContext = createContext<WorkspaceState | null>(null);

export function useModuleAccess() {
  const workspace = useContext(WorkspaceContext);
  return (module: BusinessModule) =>
    (workspace?.demo === true && (module === "assistant" || module === "documents")) ||
    allowedModule(workspace?.active?.permissions ?? [], module);
}

function Workspace({ children }: { children: ReactNode }) {
  const [view, setView] = useState<State>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [choice, setChoice] = useState("");
  const selection = useRef<AbortController | null>(null);
  const expected = useRef<string | null>(null);
  const generation = useRef(0);
  const reload = () => {
    generation.current += 1;
    setView({ kind: "loading" });
    setChoice("");
    setAttempt((n) => n + 1);
  };

  useEffect(() => {
    const controller = new AbortController();
    const epoch = generation.current;
    const stale = () => controller.signal.aborted || epoch !== generation.current;
    async function read() {
      try {
        const response = await fetch("/api/business/companies", {
          method: "POST", cache: "no-store", credentials: "same-origin", signal: controller.signal,
        });
        if (stale()) return;
        if (response.status === 401) { setView({ kind: "signIn" }); return; }
        if (!response.ok) { setView({ kind: "unavailable" }); return; }
        const data = parseCompanies(await response.json());
        if (stale()) return;
        if (data === null) { setView({ kind: "unavailable" }); return; }
        if (expected.current && !data.some((item) => item.selected && item.context === expected.current)) {
          expected.current = null;
          setView({ kind: "forbidden" });
          return;
        }
        expected.current = null;
        const active = data.find((item) => item.selected);
        setChoice(active?.id ?? data[0]?.id ?? "");
        setView(data.length ? { kind: "ready", choices: data } : { kind: "empty" });
      } catch {
        if (!stale()) setView({ kind: "unavailable" });
      }
    }
    void read();
    return () => controller.abort();
  }, [attempt]);

  useEffect(() => {
    function invalidate() {
      generation.current += 1;
      selection.current?.abort();
      selection.current = null;
      expected.current = null;
      setView({ kind: "loading" });
      setChoice("");
      setAttempt((n) => n + 1);
    }
    let channel: BroadcastChannel | null = null;
    try {
      if (typeof BroadcastChannel !== "undefined") channel = new BroadcastChannel("eporedia-business-context");
    } catch { /* Visibility checks remain available. */ }
    if (channel) channel.onmessage = (event) => {
      if (event.data === "changed") invalidate();
    };
    // A resumed tab checks its server context. Keep an unchanged workspace
    // intact, including when a camera/file picker temporarily hides the page.
    function visible() {
      if (document.visibilityState === "visible" && !selection.current) {
        generation.current += 1;
        setAttempt((n) => n + 1);
      }
    }
    window.addEventListener("eporedia-business-context", invalidate);
    document.addEventListener("visibilitychange", visible);
    window.addEventListener("pageshow", restored);
    function restored(event: PageTransitionEvent) {
      if (event.persisted) invalidate();
    }
    return () => {
      channel?.close();
      window.removeEventListener("eporedia-business-context", invalidate);
      document.removeEventListener("visibilitychange", visible);
      window.removeEventListener("pageshow", restored);
      selection.current?.abort();
    };
  }, []);

  async function select() {
    if (view.kind !== "ready" || selection.current) return;
    const target = view.choices.find((item) => item.id === choice);
    if (!target) return;
    const controller = new AbortController();
    selection.current = controller;
    generation.current += 1;
    setView({ kind: "loading" }); // Unmount the old workspace immediately.
    try {
      const response = await fetch("/api/business/select", {
        method: "POST", cache: "no-store", credentials: "same-origin",
        headers: { [CONTEXT_HEADER]: target.context, [COMPANY_HEADER]: target.id },
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      if (response.status === 401) { setView({ kind: "signIn" }); return; }
      if (!response.ok) { setView({ kind: response.status === 403 ? "forbidden" : "unavailable" }); return; }
      const context = parseContext(await response.json());
      if (controller.signal.aborted) return;
      if (!context || context === target.context) { setView({ kind: "unavailable" }); return; }
      expected.current = context;
      notifyBusinessChange(false);
      reload();
    } catch {
      if (!controller.signal.aborted) setView({ kind: "unavailable" });
    } finally {
      if (selection.current === controller) selection.current = null;
    }
  }

  const active = view.kind === "ready" ? view.choices.find((item) => item.selected) : undefined;

  function denied(status: number) {
    generation.current += 1;
    expected.current = null;
    setView({ kind: status === 401 ? "signIn" : "forbidden" });
    notifyBusinessChange(false);
  }

  return <WorkspaceContext.Provider value={{
    demo: false, view, choice, active, setChoice, select, reload, denied,
  }}>{children}</WorkspaceContext.Provider>;
}

export function BusinessProvider({ demo, children }: { demo: boolean; children: ReactNode }) {
  if (!demo) return <Workspace>{children}</Workspace>;
  return <WorkspaceContext.Provider value={{
    demo: true, view: { kind: "empty" }, choice: "",
    setChoice: () => {}, select: async () => {}, reload: () => {}, denied: () => {},
  }}>{children}</WorkspaceContext.Provider>;
}

export function CompanySelector({ locale }: { locale: Locale }) {
  const workspace = useContext(WorkspaceContext);
  const path = usePathname();
  const t = labels[locale];
  if (path === `/${locale}/account` || !workspace) return null;
  if (workspace.demo) return (
    <p className="mb-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{t.demo}</p>
  );
  const { view, active, choice, setChoice, select, reload } = workspace;
  return (
      <section className="mb-5 rounded-xl border border-slate-200 bg-white p-4">
        {view.kind === "ready" ? (
          <div className="flex flex-wrap items-end gap-3">
            <label className="min-w-0 flex-1 text-sm font-medium text-slate-800">
              <span className="block">{t.company}: {active?.name ?? t.choose}</span>
              <select value={choice} onChange={(event) => setChoice(event.target.value)}
                className="mt-2 w-full rounded-lg border border-slate-300 p-2">
                {view.choices.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </label>
            <button type="button" disabled={!choice || choice === active?.id} onClick={select}
              className="min-h-11 rounded-lg bg-[#10243c] px-4 py-2 text-sm text-white disabled:opacity-40">{t.select}</button>
          </div>
        ) : (
          <p role="status" className="text-sm text-slate-700">{t[view.kind]}</p>
        )}
        <div className="mt-3 flex flex-wrap items-center gap-4 text-sm">
          {view.kind !== "loading" && <button type="button" onClick={reload}
            className="font-medium text-teal-800 underline">{t.refresh}</button>}
          <Link href={`/${locale}/account`} className="font-medium text-teal-800 underline">{t.signIn}</Link>
        </div>
      </section>
  );
}

export default function BusinessGate({ locale, children }: {
  locale: Locale; children: ReactNode;
}) {
  const path = usePathname();
  const workspace = useContext(WorkspaceContext);
  const canAccess = useModuleAccess();
  const activeModule = path === `/${locale}/assistant` ? "assistant" :
    path === `/${locale}/documents` ? "documents" :
    path === `/${locale}/activity` ? "activity" :
    path === `/${locale}/archive` ? "archive" : null;
  if (!activeModule || (workspace?.demo && canAccess(activeModule))) return <>{children}</>;
  if (workspace?.demo) return <p role="status">{labels[locale].moduleDenied}</p>;
  const active = workspace?.active;
  if (!active || !workspace) return null;
  if (!canAccess(activeModule)) return (
    <p role="status" className="rounded-xl border border-slate-200 bg-white p-4 text-sm text-slate-700">
      {labels[locale].moduleDenied}
    </p>
  );
  return <BusinessAccess.Provider key={path + active.context}
    value={{ context: active.context, companyId: active.id, companyName: active.name,
      canUploadArchive: allowedModule(active.permissions, "archiveUpload"),
      canAskArchive: allowedModule(active.permissions, "archiveAsk"),
      canDownloadArchive: allowedModule(active.permissions, "archiveDownload"), denied: workspace.denied }}>
    {children}
  </BusinessAccess.Provider>;
}
