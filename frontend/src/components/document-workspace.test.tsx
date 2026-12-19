import { afterEach, describe, expect, it } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";

import DocumentWorkspace from "@/components/document-workspace";
import { getDictionary } from "@/i18n";

afterEach(cleanup);

for (const locale of ["it", "en"] as const) {
  describe(`DocumentWorkspace (${locale})`, () => {
    const labels = getDictionary(locale).documents;

    it("disables submission initially", () => {
      render(
        <DocumentWorkspace locale={locale} labels={labels} />
      );

      const submit = screen.getByRole("button", {
        name: labels.ask,
      });

      expect(submit.hasAttribute("disabled")).toBe(true);
    });

    it("prevents submission without documents", () => {
      render(
        <DocumentWorkspace locale={locale} labels={labels} />
      );

      fireEvent.change(screen.getByRole("textbox"), {
        target: { value: "What is the invoice total?" },
      });

      const submit = screen.getByRole("button", {
        name: labels.ask,
      });

      expect(submit.hasAttribute("disabled")).toBe(true);
    });

    it("enables submission with a document and a question", () => {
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

      expect(screen.getByText("invoice.pdf")).toBeDefined();

      fireEvent.change(screen.getByRole("textbox"), {
        target: { value: "What is the invoice total?" },
      });

      const submit = screen.getByRole("button", {
        name: labels.ask,
      });

      expect(submit.hasAttribute("disabled")).toBe(false);
    });
  });
}
