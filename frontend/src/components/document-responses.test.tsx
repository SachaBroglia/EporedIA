import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";

import DocumentWorkspace from "@/components/document-workspace";
import { getDictionary } from "@/i18n";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

for (const locale of ["it", "en"] as const) {
  describe(`Document responses (${locale})`, () => {
    const labels = getDictionary(locale).documents;

    const question =
      locale === "it"
        ? "Qual è il totale della fattura?"
        : "What is the invoice total?";

    function submitQuestion(response: Response) {
      const mockFetch = vi.fn<typeof fetch>()
        .mockResolvedValue(response);

      vi.stubGlobal("fetch", mockFetch);

      const { container } = render(
        <DocumentWorkspace locale={locale} labels={labels} />
      );

      const input = container.querySelector<HTMLInputElement>(
        'input[type="file"][multiple]'
      );

      if (!input) {
        throw new Error("File input not found");
      }

      const file = new File(["Synthetic invoice"], "invoice.pdf", {
        type: "application/pdf",
      });

      fireEvent.change(input, {
        target: { files: [file] },
      });

      fireEvent.change(screen.getByRole("textbox"), {
        target: { value: question },
      });

      fireEvent.click(
        screen.getByRole("button", { name: labels.ask })
      );

      return { mockFetch, file };
    }

    it("submits a question and displays the answer and citation", async () => {
      const answer =
        locale === "it" ? "EUR 3.050,00" : "EUR 3,050.00";

      const { mockFetch, file } = submitQuestion(
        Response.json({
          answer,
          citations: [
            {
              source_id: "S1",
              document_id: "synthetic-document-001",
              filename: "invoice.pdf",
              page_number: 1,
              chunk_index: 1,
              score: 0.85,
              text: "Synthetic invoice excerpt",
            },
          ],
          insufficient_information: false,
          language: locale,
        })
      );

      expect(await screen.findByText(answer)).toBeDefined();

      expect(mockFetch).toHaveBeenCalledTimes(1);

      const [url, options] = mockFetch.mock.calls[0];

      expect(url).toBe("/api/rag/ask");
      expect(options?.method).toBe("POST");

      const form = options?.body;

      if (!(form instanceof FormData)) {
        throw new Error("Expected FormData");
      }

      expect(form.get("question")).toBe(question);
      expect(form.get("language")).toBe(locale);
      expect(form.get("files")).toBe(file);

      expect(
        screen.getByText(`${labels.sources} (1)`)
      ).toBeDefined();

      expect(
        screen.getByText(`${labels.page} 1 · S1`)
      ).toBeDefined();

      expect(
        screen.getByText(labels.verificationNotice)
      ).toBeDefined();
    });

    it("handles insufficient information without citations", async () => {
      const answer =
        locale === "it"
          ? "Informazioni insufficienti."
          : "Insufficient information.";

      submitQuestion(
        Response.json({
          answer,
          citations: [],
          insufficient_information: true,
          language: locale,
        })
      );

      expect(await screen.findByText(answer)).toBeDefined();

      expect(
        screen.queryByText(labels.showExcerpt)
      ).toBeNull();

      expect(
        screen.queryByText(labels.verificationNotice)
      ).toBeNull();

      expect(screen.queryByRole("alert")).toBeNull();
    });

    it("displays a localized timeout error", async () => {
      submitQuestion(
        Response.json(
          { error: "REQUEST_TIMEOUT" },
          { status: 504 }
        )
      );

      const alert = await screen.findByRole("alert");

      expect(alert.textContent).toBe(
        labels.errors.REQUEST_TIMEOUT
      );

      expect(
        screen.getByRole("button", { name: labels.ask })
          .hasAttribute("disabled")
      ).toBe(false);

      expect(screen.getByDisplayValue(question)).toBeDefined();
    });
  });
}
