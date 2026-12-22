"use client";

import { createContext, useContext } from "react";

type Access = { context: string; companyId?: string; companyName?: string; canUploadArchive?: boolean; canDownloadArchive?: boolean; canAskArchive?: boolean; denied: (status: number) => void };
export const BusinessAccess = createContext<Access | null>(null);
export function useBusinessAccess() { return useContext(BusinessAccess); }

// Best-effort notification; server-side context checks remain authoritative.
export function notifyBusinessChange(local = true) {
  if (local) window.dispatchEvent(new Event("eporedia-business-context"));
  if (typeof BroadcastChannel === "undefined") return;
  try {
    const channel = new BroadcastChannel("eporedia-business-context");
    try { channel.postMessage("changed"); }
    finally { channel.close(); }
  } catch {
    // Browsers without channel access revalidate on visibility changes.
  }
}
