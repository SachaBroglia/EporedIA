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

function createFile(name: string) {
  return new File(["Synthetic document"], name, {
    type: "application/pdf",
  });
}

for (const locale of ["it", "en"] as const) {
  describe(`Document interactions (${locale})`, () => {
    const labels = getDictionary(locale).documents;

    function setup() {
      const { container } = render(
        <DocumentWorkspace locale={locale} labels={labels} />
      );

      const input = container.querySelector<HTMLInputElement>(
        'input[type="file"][multiple]'
      );

      if (!input) {
        throw new Error("File input not found");
      }

      return input;
    }

    it("accepts documents through drag and drop", () => {
      setup();

      fireEvent.drop(screen.getByText(labels.dropzone), {
        dataTransfer: {
          files: [createFile("invoice.pdf")],
          types: ["Files"],
        },
      });

      expect(screen.getByText("invoice.pdf")).toBeDefined();
      expect(screen.queryByRole("alert")).toBeNull();
    });

    it("removes a single document", () => {
      const input = setup();

      fireEvent.change(input, {
        target: {
          files: [
            createFile("first.pdf"),
            createFile("second.pdf"),
          ],
        },
      });

      fireEvent.click(
        screen.getByRole("button", {
          name: labels.removeFile.replace("{filename}", "first.pdf"),
        })
      );

      expect(screen.queryByText("first.pdf")).toBeNull();
      expect(screen.getByText("second.pdf")).toBeDefined();
    });

    it("clears all selected documents", () => {
      const input = setup();

      fireEvent.change(input, {
        target: {
          files: [
            createFile("first.pdf"),
            createFile("second.pdf"),
          ],
        },
      });

      fireEvent.click(
        screen.getByRole("button", {
          name: labels.clearFiles,
        })
      );

      expect(screen.queryByText("first.pdf")).toBeNull();
      expect(screen.queryByText("second.pdf")).toBeNull();
      expect(screen.getByText(labels.noFiles)).toBeDefined();
    });

    it("preserves existing documents after an invalid upload", () => {
      const input = setup();

      fireEvent.change(input, {
        target: { files: [createFile("invoice.pdf")] },
      });

      const invalid = new File(["Invalid"], "invalid.txt", {
        type: "text/plain",
      });

      fireEvent.change(input, {
        target: { files: [invalid] },
      });

      expect(screen.getByRole("alert").textContent).toBe(
        labels.errors.UNSUPPORTED_FORMAT
      );
      expect(screen.getByText("invoice.pdf")).toBeDefined();
      expect(screen.queryByText("invalid.txt")).toBeNull();
    });
  });
}
