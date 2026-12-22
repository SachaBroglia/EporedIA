import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BusinessAccess } from "./business-context";
import { activityLabels } from "./activity-labels";
import ActivityPanel from "./activity-panel";

const context = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const company = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const user = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const id = "dddddddd-dddd-dddd-dddd-dddddddddddd";
const entry = { id, company_id: company, user_id: user, site_id: null, resource_id: company,
  occurred_at: "2026-12-22T11:10:54.123456+00:00", action: "assistant.generate", outcome: "success" };
const refusal = { ...entry, id: user, action: "archive.download", outcome: "denied" };
const reply = () => Response.json({ context, events: [entry, refusal] });

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe.each(["it", "en"] as const)("Activity log (%s)", (locale) => {
  const t = activityLabels[locale];
  const tree = (denied: (status: number) => void, current = context) =>
    <BusinessAccess.Provider value={{ context: current, companyId: company, companyName: "Alfa", denied }}>
      <ActivityPanel locale={locale} />
    </BusinessAccess.Provider>;

  it("filters and expands event identifiers without extra requests", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(reply());
    vi.stubGlobal("fetch", fetchMock);
    render(tree(vi.fn()));
    await screen.findByText(t.actions["assistant.generate"]);
    expect(fetchMock).toHaveBeenCalledWith("/api/audit/recent", expect.objectContaining({
      method: "POST", cache: "no-store", headers: { "X-Eporedia-Context": context },
    }));
    fireEvent.click(screen.getAllByRole("button", { expanded: false })[0]);
    expect(screen.getByText(id)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: t.denied + " 1" }));
    expect(screen.queryByText(id)).toBeNull();
    expect(screen.queryByText(t.actions["assistant.generate"])).toBeNull();
    expect(screen.getByText(t.actions["archive.download"])).toBeTruthy();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "unknown" } });
    expect(screen.getByText(t.none)).toBeTruthy();
    fireEvent.click(screen.getByText(t.clear));
    expect(screen.getByText(t.actions["assistant.generate"])).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("clears the old list on refresh and handles an empty result", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(reply())
      .mockResolvedValueOnce(Response.json({ context, events: [] })));
    render(tree(vi.fn()));
    await screen.findByText(t.actions["assistant.generate"]);
    fireEvent.click(screen.getByText(t.refresh));
    expect(screen.queryByText(t.actions["assistant.generate"])).toBeNull();
    await screen.findByText(t.empty);
  });

  it("does not display another company's events", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ context,
      events: [{ ...entry, company_id: id, resource_id: id }] })));
    render(tree(vi.fn()));
    await screen.findByText(t.error);
    expect(screen.queryByRole("table")).toBeNull();
  });

  it.each([401, 403])("invalidates the workspace on %s", async (status) => {
    const denied = vi.fn();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status })));
    render(tree(denied));
    await waitFor(() => expect(denied).toHaveBeenCalledWith(status));
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("ignores an older response after changing context", async () => {
    let finish!: (response: Response) => void;
    const pending = new Promise<Response>((resolve) => { finish = resolve; });
    const fetchMock = vi.fn().mockReturnValueOnce(pending)
      .mockResolvedValueOnce(Response.json({ context: user, events: [] }));
    vi.stubGlobal("fetch", fetchMock);
    const denied = vi.fn();
    const view = render(tree(denied));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    view.rerender(tree(denied, user));
    await screen.findByText(t.empty);
    await act(async () => { finish(reply()); await pending; });
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText(t.empty)).toBeTruthy();
  });

  it("clears the log when hidden and checks access again on return", async () => {
    const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(reply())
      .mockResolvedValueOnce(new Response(null, { status: 403 })));
    const denied = vi.fn();
    render(tree(denied));
    await screen.findByRole("table");
    visibility.mockReturnValue("hidden");
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(screen.queryByRole("table")).toBeNull();
    visibility.mockReturnValue("visible");
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    await waitFor(() => expect(denied).toHaveBeenCalledWith(403));
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("allows manual retry after rate limiting", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(null, { status: 429 }))
      .mockResolvedValueOnce(reply()));
    render(tree(vi.fn()));
    await screen.findByText(t.limited);
    fireEvent.click(screen.getByText(t.refresh));
    await screen.findByText(t.actions["assistant.generate"]);
  });
});
