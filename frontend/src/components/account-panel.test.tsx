import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import AccountPanel from "./account-panel";
import { accountLabels } from "./account-labels";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe.each(["it", "en"] as const)("Account (%s)", (locale) => {
  const labels = accountLabels[locale];

  it("offers a native same-origin sign-in form after a 401", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    render(<AccountPanel locale={locale} />);
    const button = await screen.findByRole("button", { name: labels.login });
    const form = button.closest("form");
    expect(form?.getAttribute("method")?.toLowerCase()).toBe("post");
    expect(form?.getAttribute("action")).toBe(`/api/auth/login?locale=${locale}`);
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/session", expect.objectContaining({ cache: "no-store", credentials: "same-origin" }));
  });

  it("signs out only after server confirmation", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(Response.json({ authenticated: true }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    render(<AccountPanel locale={locale} />);
    fireEvent.click(await screen.findByRole("button", { name: labels.logout }));
    await screen.findByRole("button", { name: labels.login });
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/logout", expect.objectContaining({ method: "POST", credentials: "same-origin" }));
  });

  it("does not claim sign-out when the backend refuses it", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(Response.json({ authenticated: true }))
      .mockResolvedValueOnce(new Response(null, { status: 503 })));
    render(<AccountPanel locale={locale} />);
    fireEvent.click(await screen.findByRole("button", { name: labels.logout }));
    expect((await screen.findByRole("alert")).textContent).toBe(labels.logoutFailed);
    expect(screen.queryByRole("button", { name: labels.login })).toBeNull();
    expect(screen.getByRole("button", { name: labels.logout })).toBeTruthy();
  });

  it("allows retry when the session check is unavailable", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockResolvedValueOnce(new Response(null, { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);
    render(<AccountPanel locale={locale} />);
    await screen.findByText(labels.unavailable);
    fireEvent.click(screen.getByRole("button", { name: labels.refresh }));
    await screen.findByRole("button", { name: labels.login });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  });

  it("rejects malformed success payload and does not display authenticated controls", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ authenticated: "true" })));
    render(<AccountPanel locale={locale} />);
    await screen.findByText(labels.unavailable);
    expect(screen.queryByRole("button", { name: labels.logout })).toBeNull();
  });
});
