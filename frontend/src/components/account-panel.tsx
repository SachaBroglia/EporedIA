"use client";

import { useEffect, useRef, useState } from "react";
import { notifyBusinessChange } from "./business-context";
import { accountLabels } from "./account-labels";

type Locale = keyof typeof accountLabels;
type Status = "checking" | "signedOut" | "signedIn" | "unavailable" | "throttled";
type Notice = "failed" | "unavailable" | "throttled";

export default function AccountPanel({ locale, notice }: { locale: Locale; notice?: Notice }) {
  const labels = accountLabels[locale];
  const [status, setStatus] = useState<Status>("checking");
  const [revision, setRevision] = useState(0);
  const [loggingOut, setLoggingOut] = useState(false);
  const [logoutError, setLogoutError] = useState(false);
  const logoutRequest = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    async function check() {
      try {
        const response = await fetch("/api/auth/session", {
          signal: controller.signal, credentials: "same-origin", cache: "no-store",
        });
        let result: Status = response.status === 401 ? "signedOut"
          : response.status === 429 ? "throttled" : "unavailable";
        if (response.status === 200) {
          const data: unknown = await response.json();
          if (typeof data === "object" && data !== null &&
            "authenticated" in data && data.authenticated === true) result = "signedIn";
        }
        if (!controller.signal.aborted) setStatus(result);
      } catch {
        if (!controller.signal.aborted) setStatus("unavailable");
      }
    }
    void check();
    return () => controller.abort();
  }, [revision]);

  useEffect(() => {
    return () => logoutRequest.current?.abort();
  }, []);

  function refresh() {
    setStatus("checking");
    setLogoutError(false);
    setRevision((value) => value + 1);
  }

  async function logout() {
    if (logoutRequest.current) return;
    const controller = new AbortController();
    logoutRequest.current = controller;
    setLoggingOut(true);
    setLogoutError(false);
    try {
      const response = await fetch("/api/auth/logout", {
        method: "POST", cache: "no-store", credentials: "same-origin", signal: controller.signal,
      });
      if (!controller.signal.aborted) {
        if (response.status === 204) {
          notifyBusinessChange();
          setStatus("signedOut");
        }
        else setLogoutError(true);
      }
    } catch {
      if (!controller.signal.aborted) setLogoutError(true);
    } finally {
      logoutRequest.current = null;
      if (!controller.signal.aborted) setLoggingOut(false);
    }
  }

  return (
    <section className="max-w-2xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
      <p role="status" className="font-medium text-slate-900">{labels[status]}</p>
      {notice && <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{labels[notice]}</p>}
      {logoutError && <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-800">{labels.logoutFailed}</p>}
      <div className="mt-5 flex flex-wrap items-center gap-3">
        {status === "signedOut" && (
          <form action={`/api/auth/login?locale=${locale}`} method="POST">
            <button type="submit" className="min-h-11 rounded-lg bg-[#10243c] px-5 py-2 text-sm font-semibold text-white">{labels.login}</button>
          </form>
        )}
        {status === "signedIn" && (
          <button type="button" disabled={loggingOut} onClick={logout} className="min-h-11 rounded-lg bg-[#10243c] px-5 py-2 text-sm font-semibold text-white disabled:opacity-50">
            {loggingOut ? labels.loggingOut : labels.logout}
          </button>
        )}
        <button type="button" disabled={status === "checking" || loggingOut} onClick={refresh} className="min-h-11 rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 disabled:opacity-50">
          {labels.refresh}
        </button>
      </div>
      <p className="mt-6 text-sm leading-6 text-slate-600">{labels.limitation}</p>
    </section>
  );
}
