import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ArchiveCatalog from "./archive-catalog";
import ArchiveWorkspace from "./archive-workspace";
import { catalogLabels } from "./archive-catalog-labels";
import { archiveLabels } from "./archive-labels";
import { BusinessAccess } from "./business-context";
import type { CatalogDocument, CatalogPage } from "../lib/archive-catalog-contract";

const context = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const company = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const id = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const version = "dddddddd-dddd-dddd-dddd-dddddddddddd";
const another = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee";
const row: CatalogDocument = {
  document_id: id, title: "Synthetic invoice", category: "invoice",
  document_date: "2026-01-05", site_id: null, version_id: version,
  version_number: 1, original_filename: "synthetic.pdf",
  content_type: "application/pdf", byte_size: 100,
};
const secondRow: CatalogDocument = {
  ...row, document_id: another, version_id: context, title: "Second document",
  original_filename: "second.pdf", document_date: null,
};
const first: CatalogPage = { company_id: company, documents: [row],
  next_cursor: { date: row.document_date, id } };
const second: CatalogPage = { company_id: company, documents: [secondRow], next_cursor: null };
const empty: CatalogPage = { company_id: company, documents: [], next_cursor: null };

function mount(locale: "it" | "en", { workspace = false, canUpload = false, canDownload = false, deny = vi.fn() } = {}) {
  const view = render(<BusinessAccess.Provider value={{
    context, companyId: company, canUploadArchive: canUpload, canDownloadArchive: canDownload, denied: deny,
  }}>
    {workspace ? <ArchiveWorkspace locale={locale} /> : <ArchiveCatalog locale={locale} />}
  </BusinessAccess.Provider>);
  return { ...view, t: catalogLabels[locale], deny };
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe.each(["it", "en"] as const)("Archive catalog (%s)", (locale) => {
  it("renders localized metadata for the selected company without file URLs", async () => {
    const fetchMock = vi.fn().mockResolvedValue(Response.json(first));
    vi.stubGlobal("fetch", fetchMock);
    const { t } = mount(locale);
    await screen.findByText(row.title);
    expect(screen.getByRole("table", { name: t.catalog })).toBeTruthy();
    expect(screen.getByText(row.original_filename)).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
    expect(fetchMock).toHaveBeenCalledWith("/api/archive/list", expect.objectContaining({
      method: "POST", cache: "no-store", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Eporedia-Context": context },
    }));
  });
});

it("navigates forward and back using the server cursor", async () => {
  const fetchMock = vi.fn().mockResolvedValueOnce(Response.json(first))
    .mockResolvedValueOnce(Response.json(second)).mockResolvedValueOnce(Response.json(first));
  vi.stubGlobal("fetch", fetchMock);
  const { t } = mount("it");
  await screen.findByText(row.title);
  fireEvent.click(screen.getByRole("button", { name: t.next }));
  await screen.findByText(secondRow.title);
  expect(screen.queryByText(row.title)).toBeNull();
  expect(JSON.parse(fetchMock.mock.calls[1][1].body).before).toEqual(first.next_cursor);
  fireEvent.click(screen.getByRole("button", { name: t.previous }));
  await screen.findByText(row.title);
  expect(JSON.parse(fetchMock.mock.calls[2][1].body).before).toBeNull();
});

it("searches only after submission, passes filters in the body and resets the cursor", async () => {
  const fetchMock = vi.fn().mockResolvedValueOnce(Response.json(first))
    .mockResolvedValueOnce(Response.json(second)).mockResolvedValueOnce(Response.json(empty));
  vi.stubGlobal("fetch", fetchMock);
  const { t } = mount("en");
  await screen.findByText(row.title);
  fireEvent.click(screen.getByRole("button", { name: t.next }));
  await screen.findByText(secondRow.title);
  fireEvent.change(screen.getByLabelText(t.search), { target: { value: "  synthetic  " } });
  fireEvent.change(screen.getByLabelText(t.category), { target: { value: "invoice" } });
  fireEvent.change(screen.getByLabelText(t.from), { target: { value: "2026-01-01" } });
  fireEvent.change(screen.getByLabelText(t.to), { target: { value: "2026-12-31" } });
  expect(fetchMock).toHaveBeenCalledTimes(2);
  fireEvent.click(screen.getByRole("button", { name: t.apply }));
  await screen.findByText(t.none);
  expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toEqual({
    search: "synthetic", category: "invoice", date_from: "2026-01-01",
    date_to: "2026-12-31", limit: 25, before: null,
  });
  expect(screen.queryByText(secondRow.title)).toBeNull();
});

it("rejects a reversed date range without a request", async () => {
  const fetchMock = vi.fn().mockResolvedValueOnce(Response.json(empty));
  vi.stubGlobal("fetch", fetchMock);
  const { t } = mount("it");
  await screen.findByText(t.none);
  fireEvent.change(screen.getByLabelText(t.from), { target: { value: "2026-12-31" } });
  fireEvent.change(screen.getByLabelText(t.to), { target: { value: "2026-01-01" } });
  fireEvent.click(screen.getByRole("button", { name: t.apply }));
  expect(screen.getByRole("alert").textContent).toBe(t.invalid);
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

it("ignores an earlier search even if its response arrives after the new result", async () => {
  let finish!: (response: Response) => void;
  const waiting = new Promise<Response>((resolve) => { finish = resolve; });
  const fetchMock = vi.fn().mockReturnValueOnce(waiting)
    .mockResolvedValueOnce(Response.json(second));
  vi.stubGlobal("fetch", fetchMock);
  const { t } = mount("en");
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
  fireEvent.change(screen.getByLabelText(t.search), { target: { value: "Second" } });
  fireEvent.click(screen.getByRole("button", { name: t.apply }));
  await screen.findByText(secondRow.title);
  expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
  await act(async () => { finish(Response.json(first)); });
  expect(screen.queryByText(row.title)).toBeNull();
  expect(screen.getByText(secondRow.title)).toBeTruthy();
});

it("rejects another company's page and can explicitly retry", async () => {
  const fetchMock = vi.fn().mockResolvedValueOnce(Response.json({ ...first, company_id: another }))
    .mockResolvedValueOnce(Response.json(first));
  vi.stubGlobal("fetch", fetchMock);
  const { t } = mount("it");
  expect((await screen.findByRole("alert")).textContent).toBe(t.failed);
  expect(screen.queryByText(row.title)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: t.refresh }));
  await screen.findByText(row.title);
});

it("removes results and invalidates the workspace when authorization is refused", async () => {
  const fetchMock = vi.fn().mockResolvedValueOnce(Response.json(first))
    .mockResolvedValueOnce(new Response(null, { status: 403 }));
  vi.stubGlobal("fetch", fetchMock);
  const { t, deny } = mount("en");
  await screen.findByText(row.title);
  fireEvent.click(screen.getByRole("button", { name: t.refresh }));
  await waitFor(() => expect(deny).toHaveBeenCalledWith(403));
  expect(screen.queryByText(row.title)).toBeNull();
});

it("aborts pending catalog request when the old workspace unmounts", async () => {
  const fetchMock = vi.fn().mockReturnValue(new Promise<Response>(() => {}));
  vi.stubGlobal("fetch", fetchMock);
  const { unmount } = mount("it");
  await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
  const pending = fetchMock.mock.calls[0][1].signal;
  unmount();
  expect(pending.aborted).toBe(true);
});

it("does not render persistent upload form for a read-only user", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json(first)));
  const { t } = mount("it", { workspace: true });
  await screen.findByText(row.title);
  expect(screen.queryByText(t.add)).toBeNull();
  expect(screen.queryByLabelText(archiveLabels.it.file)).toBeNull();
});

it("refreshes the catalog after a confirmed upload", async () => {
  let listCalls = 0;
  const fetchMock = vi.fn(async (url: string, init: RequestInit) => {
    if (url === "/api/archive/list") {
      listCalls += 1;
      return Response.json(listCalls === 1 ? empty : first);
    }
    expect(url).toBe("/api/archive/upload");
    const requestId = new Headers(init.headers).get("X-Eporedia-Request");
    return Response.json({ company_id: company, document_id: id, version_id: version,
      request_id: requestId, byte_size: 4, state: "ready" });
  });
  vi.stubGlobal("fetch", fetchMock);
  const { t } = mount("it", { workspace: true, canUpload: true });
  await screen.findByText(t.none);
  const summary = screen.getByText(t.add);
  fireEvent.click(summary);
  const details = summary.closest("details");
  if (details) details.open = true;
  const upload = archiveLabels.it;
  const bytes = new Uint8Array([37, 80, 68, 70]);
  const file = new File([bytes], "synthetic.pdf", { type: "application/pdf" });
  Object.defineProperty(file, "arrayBuffer", { value: async () => bytes.buffer });
  fireEvent.change(screen.getByLabelText(upload.name), { target: { value: row.title } });
  fireEvent.change(screen.getByLabelText(upload.file), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: upload.upload }));
  await screen.findByText(upload.success);
  await screen.findByText(row.title);
  expect(listCalls).toBe(2);
});

function downloadReply(companyId = company) {
  return new Response(new Uint8Array(row.byte_size), { headers: {
    "X-Eporedia-Company": companyId, "X-Eporedia-Document": id,
    "X-Eporedia-Version": version, "Content-Type": "application/octet-stream",
    "Content-Length": String(row.byte_size),
    "Content-Disposition": 'attachment; filename="document-' + version + '.pdf"',
  } });
}

it("allows a download-authorized user without upload rights to retrieve the exact original", async () => {
  const fetchMock = vi.fn().mockResolvedValueOnce(Response.json(first))
    .mockResolvedValueOnce(downloadReply());
  vi.stubGlobal("fetch", fetchMock);
  const create = vi.fn(() => "blob:synthetic");
  const revoke = vi.fn();
  const originalURL = URL;
  class MockURL extends originalURL {
    static createObjectURL = create;
    static revokeObjectURL = revoke;
  }
  vi.stubGlobal("URL", MockURL);
  let name = "";
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    name = this.download;
  });
  try {
    const { t } = mount("it", { canDownload: true });
    await screen.findByText(row.title);
    fireEvent.click(screen.getByRole("button", { name: t.download + ": " + row.original_filename }));
    await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
    expect(name).toBe(row.original_filename);
    expect(create).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/archive/download", expect.objectContaining({
      method: "POST", headers: { "X-Eporedia-Context": context,
        "X-Eporedia-Document": id, "X-Eporedia-Version": version },
    }));
    await waitFor(() => expect(revoke).toHaveBeenCalledWith("blob:synthetic"), { timeout: 2000 });
  } finally { click.mockRestore(); }
});

it("refuses a response for another company and permits retry", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json(first))
    .mockResolvedValueOnce(downloadReply(another)));
  const { t } = mount("en", { canDownload: true });
  await screen.findByText(row.title);
  const button = screen.getByRole("button", { name: t.download + ": " + row.original_filename });
  fireEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toBe(t.downloadFailed);
  expect((button as HTMLButtonElement).disabled).toBe(false);
});

it("cancels the download when the selected catalog page is replaced", async () => {
  let finish!: (response: Response) => void;
  const waiting = new Promise<Response>((resolve) => { finish = resolve; });
  const fetchMock = vi.fn().mockResolvedValueOnce(Response.json(first))
    .mockReturnValueOnce(waiting).mockResolvedValueOnce(Response.json(second));
  vi.stubGlobal("fetch", fetchMock);
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  try {
    const { t } = mount("it", { canDownload: true });
    await screen.findByText(row.title);
    fireEvent.click(screen.getByRole("button", { name: t.download + ": " + row.original_filename }));
    fireEvent.click(screen.getByRole("button", { name: t.next }));
    await screen.findByText(secondRow.title);
    expect(fetchMock.mock.calls[1][1].signal.aborted).toBe(true);
    await act(async () => { finish(downloadReply()); });
    expect(click).not.toHaveBeenCalled();
  } finally { click.mockRestore(); }
});

it("invalidates the workspace if download authorization is refused", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json(first))
    .mockResolvedValueOnce(new Response(null, { status: 403 })));
  const { t, deny } = mount("en", { canDownload: true });
  await screen.findByText(row.title);
  fireEvent.click(screen.getByRole("button", { name: t.download + ": " + row.original_filename }));
  await waitFor(() => expect(deny).toHaveBeenCalledWith(403));
});


it("does not offer downloads to a catalog-only user", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json(first)));
  const { t } = mount("it");
  await screen.findByText(row.title);
  expect(screen.queryByRole("button", { name: t.download + ": " + row.original_filename })).toBeNull();
});
