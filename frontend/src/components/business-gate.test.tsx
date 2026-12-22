import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import BusinessGate, { BusinessProvider, CompanySelector, businessLabels, useModuleAccess } from "./business-gate";
import OverviewModules from "./overview-modules";
import { notifyBusinessChange, useBusinessAccess } from "./business-context";

const route = vi.hoisted(() => ({ path: "/it/assistant" }));
vi.mock("next/navigation", () => ({ usePathname: () => route.path }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) =>
  <a href={href}>{children}</a> }));

const a = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const b = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const old = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const updated = "dddddddd-dddd-dddd-dddd-dddddddddddd";
const list = (active: string | null, context = old, grants = ["assistant.generate"]) => Response.json({
  companies: [a, b].map((id) => ({
    id, name: id === a ? "Alfa" : "Beta", context, selected: id === active, permissions: id === active ? grants : [],
  })),
});

function PrivateWorkspace() {
  const access = useBusinessAccess();
  const [draft, setDraft] = useState("");
  return <div>
    <p>{access?.context ?? "demo"}</p>
    {access?.canUploadArchive && <p>Archive upload action</p>}
    <input aria-label="Draft" value={draft} onChange={(event) => setDraft(event.target.value)} />
    <button onClick={() => access?.denied(403)}>Refuse access</button>
  </div>;
}

beforeEach(() => { vi.stubGlobal("BroadcastChannel", undefined); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe.each(["it", "en"] as const)("Company workspace (%s)", (locale) => {
  const t = businessLabels[locale];
  function tree(demo = false) {
    return <BusinessProvider demo={demo}>
      <CompanySelector locale={locale} />
      <NavigationProbe />
      <BusinessGate locale={locale}><PrivateWorkspace /></BusinessGate>
    </BusinessProvider>;
  }
  function mount(demo = false, path = "assistant") {
    route.path = `/${locale}/${path}`;
    return render(tree(demo));
  }

  function NavigationProbe() {
    const canAccess = useModuleAccess();
    return <>
      {canAccess("assistant") && <a href={`/${locale}/assistant`}>Assistant menu</a>}
      {canAccess("documents") && <a href={`/${locale}/documents`}>Documents menu</a>}
      {canAccess("activity") && <a href={`/${locale}/activity`}>Activity menu</a>}
      {canAccess("archive") && <a href={`/${locale}/archive`}>Archive menu</a>}
    </>;
  }

  it("does not render a workspace without a session", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 401 })));
    mount();
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe(t.signIn));
    expect(screen.queryByRole("textbox", { name: "Draft" })).toBeNull();
  });

  it("requires selection and uses the returned server context", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(list(null))
      .mockResolvedValueOnce(Response.json({ context: updated }))
      .mockResolvedValueOnce(list(b, updated));
    vi.stubGlobal("fetch", fetchMock);
    mount();
    const picker = await screen.findByRole("combobox");
    expect(screen.queryByRole("textbox")).toBeNull();
    fireEvent.change(picker, { target: { value: b } });
    fireEvent.click(screen.getByRole("button", { name: t.select }));
    await screen.findByText(updated);
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/business/select", expect.objectContaining({
      headers: { "X-Eporedia-Context": old, "X-Eporedia-Company": b },
    }));
  });

  it("unmounts the previous workspace and clears its draft on switch", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(list(a))
      .mockResolvedValueOnce(Response.json({ context: updated }))
      .mockResolvedValueOnce(list(b, updated)));
    mount();
    const draft = await screen.findByRole("textbox", { name: "Draft" });
    fireEvent.change(draft, { target: { value: "private draft" } });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: b } });
    fireEvent.click(screen.getByRole("button", { name: t.select }));
    expect(screen.queryByDisplayValue("private draft")).toBeNull();
    await screen.findByText(updated);
    expect((screen.getByRole("textbox") as HTMLInputElement).value).toBe("");
  });

  it("clears the workspace when access is denied", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(list(a)));
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Refuse access" }));
    expect(screen.getByRole("status").textContent).toBe(t.forbidden);
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("blocks direct document navigation when only read access is granted", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(list(a, old, ["documents.read"])));
    mount(false, "documents");
    await screen.findByText(t.moduleDenied);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByText("Documents menu")).toBeNull();
    expect(screen.queryByText("Assistant menu")).toBeNull();
  });

  it("removes menus and private content when switching to an unprivileged company", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(list(a))
      .mockResolvedValueOnce(Response.json({ context: updated }))
      .mockResolvedValueOnce(list(b, updated, [])));
    mount();
    await screen.findByText("Assistant menu");
    fireEvent.change(screen.getByRole("combobox"), { target: { value: b } });
    fireEvent.click(screen.getByRole("button", { name: t.select }));
    await screen.findByText(t.moduleDenied);
    expect(screen.queryByText("Assistant menu")).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("shares the selected company across module navigation", async () => {
    const fetchMock = vi.fn().mockResolvedValue(list(a, old,
      ["assistant.generate", "documents.upload", "documents.read", "documents.ask"]));
    vi.stubGlobal("fetch", fetchMock);
    const { rerender } = mount();
    await screen.findByText("Documents menu");
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "private draft" } });
    route.path = `/${locale}/documents`;
    rerender(tree());
    expect(screen.getByText(old)).toBeTruthy();
    expect((screen.getByRole("textbox") as HTMLInputElement).value).toBe("");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("invalidates the shared context after same-tab logout", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(list(a))
      .mockResolvedValue(new Response(null, { status: 401 })));
    mount();
    await screen.findByText("Assistant menu");
    act(() => notifyBusinessChange());
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe(t.signIn));
    expect(screen.queryByText("Assistant menu")).toBeNull();
  });

  it("filters dashboard cards with the same permissions", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(list(a)));
    route.path = `/${locale}`;
    render(<BusinessProvider demo={false}>
      <OverviewModules open="Open" modules={[
        { id: "assistant", title: "Assistant card", href: "/assistant", description: "" },
        { id: "documents", title: "Documents card", href: "/documents", description: "" },
      ]} />
    </BusinessProvider>);
    await screen.findByText("Assistant card");
    expect(screen.queryByText("Documents card")).toBeNull();
  });

  it("allows archive navigation and upload with both company-wide archive grants", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(list(a, old, ["archive.read", "archive.upload"])));
    mount(false, "archive");
    await screen.findByText("Archive menu");
    expect(screen.getByRole("textbox", { name: "Draft" })).toBeTruthy();
    expect(screen.getByText("Archive upload action")).toBeTruthy();
    expect(screen.queryByText("Documents menu")).toBeNull();
  });

  it("allows read-only archive navigation without an upload action", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(list(a, old, ["archive.read"])));
    mount(false, "archive");
    await screen.findByText("Archive menu");
    expect(screen.getByRole("textbox", { name: "Draft" })).toBeTruthy();
    expect(screen.queryByText("Archive upload action")).toBeNull();
  });

  it("blocks archive access for a user with upload but no archive read grant", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(list(a, old, ["archive.upload"])));
    mount(false, "archive");
    await screen.findByText(t.moduleDenied);
    expect(screen.queryByText("Archive menu")).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("allows log navigation with the company review permission", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(list(a, old, ["audit.read"])));
    mount(false, "activity");
    await screen.findByText("Activity menu");
    expect(screen.getByRole("textbox")).toBeTruthy();
  });

  it("blocks an export-only user on the direct activity URL", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(list(a, old, ["audit.export"])));
    mount(false, "activity");
    await screen.findByText(t.moduleDenied);
    expect(screen.queryByText("Activity menu")).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("keeps activity hidden in the demo", () => {
    mount(true, "activity");
    expect(screen.getByText(t.moduleDenied)).toBeTruthy();
    expect(screen.queryByText("Activity menu")).toBeNull();
  });

  it("never exposes persistent archive in synthetic demo mode", () => {
    mount(true, "archive");
    expect(screen.getByText(t.moduleDenied)).toBeTruthy();
    expect(screen.queryByText("Archive menu")).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("keeps the existing synthetic workspace in explicit demo mode", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    mount(true);
    expect(screen.getByText(t.demo)).toBeTruthy();
    expect(screen.getByRole("textbox")).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
