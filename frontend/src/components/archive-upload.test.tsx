import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ArchiveUpload from "./archive-upload";
import { archiveLabels } from "./archive-labels";
import { BusinessAccess } from "./business-context";
import { ARCHIVE_MAX_BYTES } from "../lib/business-contract";

const context = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const company = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const id = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const version = "dddddddd-dddd-dddd-dddd-dddddddddddd";
const bytes = new Uint8Array([37, 80, 68, 70]);

function file(size = bytes.length) {
  const value = new File([bytes], "synthetic.pdf", { type: "application/pdf" });
  Object.defineProperty(value, "arrayBuffer", { value: async () => bytes.buffer });
  Object.defineProperty(value, "size", { value: size });
  return value;
}

function receipt(init: RequestInit, overrides = {}) {
  const requestId = new Headers(init.headers).get("X-Eporedia-Request");
  return Response.json({
    document_id: id, version_id: version, company_id: company,
    request_id: requestId, byte_size: bytes.length, state: "ready", ...overrides,
  });
}

function mount(locale: "it" | "en", deny = vi.fn()) {
  const result = render(<BusinessAccess.Provider value={{ context, companyId: company, denied: deny }}>
    <ArchiveUpload locale={locale} />
  </BusinessAccess.Provider>);
  const t = archiveLabels[locale];
  fireEvent.change(screen.getByLabelText(t.name), { target: { value: "Fictitious document" } });
  fireEvent.change(screen.getByLabelText(t.file), { target: { files: [file()] } });
  return { ...result, t, deny };
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe.each(["it", "en"] as const)("Archive upload (%s)", (locale) => {
  it("saves only with the original session context and validates the receipt", async () => {
    const fetchMock = vi.fn(async (_url: string, init: RequestInit) => receipt(init));
    vi.stubGlobal("fetch", fetchMock);
    const { t } = mount(locale);
    fireEvent.click(screen.getByRole("button", { name: t.upload }));
    expect((await screen.findByRole("status")).textContent).toBe(t.success);
    const [url, init] = fetchMock.mock.calls[0];
    const headers = new Headers(init.headers);
    expect(url).toBe("/api/archive/upload");
    expect(headers.get("X-Eporedia-Context")).toBe(context);
    expect(headers.get("X-Eporedia-Company")).toBeNull();
    expect(headers.get("X-Eporedia-Request")).toBeTruthy();
    expect(JSON.parse(init.body as string)).toEqual({
      title: "Fictitious document", category: "invoice",
      original_filename: "synthetic.pdf", content_type: "application/pdf", content: "JVBERg==",
    });
    expect(screen.queryByRole("button", { name: t.upload })).toBeNull();
  });
});

it("retains the logical request ID across an uncertain result and retry", async () => {
  const fetchMock = vi.fn(async (_url: string, init: RequestInit) => receipt(init))
    .mockResolvedValueOnce(new Response(null, { status: 503 }));
  vi.stubGlobal("fetch", fetchMock);
  const { t } = mount("it");
  fireEvent.click(screen.getByRole("button", { name: t.upload }));
  expect((await screen.findByRole("alert")).textContent).toBe(t.uncertain);
  expect(screen.getByLabelText(t.name).closest("fieldset")?.disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: t.retry }));
  await screen.findByText(t.success);
  const [first, second] = fetchMock.mock.calls.map((call) => call[1]);
  expect(new Headers(first.headers).get("X-Eporedia-Request")).toBe(new Headers(second.headers).get("X-Eporedia-Request"));
  expect(first.body).toBe(second.body);
});

it("does not claim success for a receipt from a different company", async () => {
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) =>
    receipt(init, { company_id: id })));
  const { t } = mount("en");
  fireEvent.click(screen.getByRole("button", { name: t.upload }));
  expect((await screen.findByRole("alert")).textContent).toBe(t.uncertain);
  expect(screen.queryByText(t.success)).toBeNull();
});

it("rejects a file that exceeds the limit before a request", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  const { t } = mount("it");
  fireEvent.change(screen.getByLabelText(t.file), { target: { files: [file(ARCHIVE_MAX_BYTES + 1)] } });
  fireEvent.click(screen.getByRole("button", { name: t.upload }));
  expect((await screen.findByRole("alert")).textContent).toBe(t.tooLarge);
  expect(fetchMock).not.toHaveBeenCalled();
});

it("invalidates the workspace when authorisation changes", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 403 })));
  const { t, deny } = mount("en");
  fireEvent.click(screen.getByRole("button", { name: t.upload }));
  await waitFor(() => expect(deny).toHaveBeenCalledWith(403));
  expect(screen.queryByText(t.success)).toBeNull();
});

it("aborts pending upload on workspace unmount", async () => {
  const fetchMock = vi.fn((url: string, init: RequestInit) => {
    expect(url).toBe("/api/archive/upload");
    expect(init.method).toBe("POST");
    return new Promise<Response>(() => {});
  });
  vi.stubGlobal("fetch", fetchMock);
  const { t, unmount } = mount("it");
  fireEvent.click(screen.getByRole("button", { name: t.upload }));
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
  const signal = fetchMock.mock.calls[0][1].signal;
  unmount();
  expect(signal?.aborted).toBe(true);
});
