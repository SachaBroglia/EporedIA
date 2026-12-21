import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ArchiveAsk from "./archive-ask";
import { BusinessAccess } from "./business-context";

const context = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
const company = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb";
const id = "cccccccc-cccc-cccc-cccc-cccccccccccc";
const version = "dddddddd-dddd-dddd-dddd-dddddddddddd";
const pair = { document_id: id, version_id: version };
const other = { document_id: version, version_id: id };
const row = { ...pair, title: "Invoice", category: "invoice", document_date: null,
  original_filename: "test.pdf", content_type: "application/pdf", byte_size: 100, site_id: null, version_number: 1 };
const documents = [row, { ...row, ...other, title: "Contract" }];
const reply = { company_id: company, documents: [pair], language: "it", answer: "Synthetic answer",
  insufficient_information: false, citations: [{ ...pair, source_id: "S1", page_number: 1, text: "Synthetic excerpt" }] };
function mount(locale: "it" | "en" = "it", allowed = true) {
  const denied = vi.fn();
  const view = render(<BusinessAccess.Provider value={{ context, companyId: company, canAskArchive: allowed, denied }}>
    <ArchiveAsk locale={locale} documents={documents} />
  </BusinessAccess.Provider>);
  return { ...view, denied };
}
function send(compare = false) {
  const fields = screen.getAllByRole("combobox");
  fireEvent.change(fields[0], { target: { value: version } });
  if (compare) fireEvent.change(fields[1], { target: { value: id } });
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "  Due date?  " } });
  fireEvent.click(screen.getByRole("button"));
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe.each(["it", "en"] as const)("Archive AI (%s)", (locale) => {
  it("uses only the selected version and displays its source", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(Response.json({ ...reply, language: locale }));
    vi.stubGlobal("fetch", fetchMock);
    mount(locale);
    expect(fetchMock).not.toHaveBeenCalled();
    send();
    await screen.findByText(reply.answer);
    expect(screen.getByText("Synthetic excerpt")).toBeTruthy();
    expect(fetchMock.mock.calls[0][0]).toBe("/api/archive/ask");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      documents: [pair], language: locale, question: "Due date?",
    });
    expect(fetchMock.mock.calls[0][1].headers["X-Eporedia-Context"]).toBe(context);
  });
});

it("hides the panel without the dedicated permission", () => {
  mount("it", false);
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("flags a comparison that only cites one document", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ ...reply, documents: [pair, other] })));
  mount();
  send(true);
  await screen.findByText("Le fonti coprono solo uno dei due documenti.");
  fireEvent.change(screen.getAllByRole("combobox")[1], { target: { value: "" } });
  expect(screen.queryByText(reply.answer)).toBeNull();
});

it("refuses answers for a different company", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json({ ...reply, company_id: id })));
  mount();
  send();
  await screen.findByRole("alert");
  expect(screen.queryByText(reply.answer)).toBeNull();
});

it("cancels work on unmount and discards late answers", async () => {
  let finish!: (value: Response) => void;
  const waiting = new Promise<Response>((resolve) => { finish = resolve; });
  const mock = vi.fn().mockReturnValueOnce(waiting);
  vi.stubGlobal("fetch", mock);
  const { unmount } = mount();
  send();
  unmount();
  expect(mock.mock.calls[0][1].signal.aborted).toBe(true);
  await act(async () => { finish(Response.json(reply)); });
  expect(screen.queryByText(reply.answer)).toBeNull();
});

it("invalidates the workspace when authorization is revoked", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(new Response(null, { status: 403 })));
  const { denied } = mount();
  send();
  await waitFor(() => expect(denied).toHaveBeenCalledWith(403));
});

it("discards a delayed response after cancellation", async () => {
  let finish!: (value: Response) => void;
  const waiting = new Promise<Response>((resolve) => { finish = resolve; });
  vi.stubGlobal("fetch", vi.fn().mockReturnValueOnce(waiting));
  mount();
  send();
  fireEvent.click(screen.getByRole("button", { name: "Annulla" }));
  await act(async () => { finish(Response.json(reply)); });
  expect(screen.queryByText(reply.answer)).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});
