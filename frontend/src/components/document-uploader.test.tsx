import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";

import DocumentUploader from "@/components/document-uploader";
import { getDictionary } from "@/i18n";

afterEach(cleanup);

function createFile(name: string) {
  return new File(["Synthetic document"], name, {
    type: "application/pdf",
    lastModified: 1000,
  });
}

for (const locale of ["it", "en"] as const) {
  describe(`DocumentUploader (${locale})`, () => {
    const labels = getDictionary(locale).documents;

    function setup(files: File[] = []) {
      const onFilesChange = vi.fn();

      const { container } = render(
        <DocumentUploader
          locale={locale}
          labels={labels}
          files={files}
          onFilesChange={onFilesChange}
        />
      );

      const input = container.querySelector<HTMLInputElement>(
        'input[type="file"][multiple]'
      );

      if (!input) {
        throw new Error("File input not found");
      }

      return { input, onFilesChange };
    }

    it("rejects unsupported file formats", () => {
      const { input, onFilesChange } = setup();

      const file = new File(["Example"], "document.txt", {
        type: "text/plain",
      });

      fireEvent.change(input, {
        target: { files: [file] },
      });

      expect(screen.getByRole("alert").textContent).toBe(
        labels.errors.UNSUPPORTED_FORMAT
      );
      expect(onFilesChange).not.toHaveBeenCalled();
    });

    it("rejects empty files", () => {
      const { input, onFilesChange } = setup();

      const file = new File([], "empty.pdf", {
        type: "application/pdf",
      });

      fireEvent.change(input, {
        target: { files: [file] },
      });

      expect(screen.getByRole("alert").textContent).toBe(
        labels.errors.INVALID_FILE
      );
      expect(onFilesChange).not.toHaveBeenCalled();
    });

    it("rejects duplicate files", () => {
      const existing = createFile("invoice.pdf");
      const { input, onFilesChange } = setup([existing]);

      fireEvent.change(input, {
        target: { files: [createFile("invoice.pdf")] },
      });

      expect(screen.getByRole("alert").textContent).toBe(
        labels.errors.DUPLICATE_FILE
      );
      expect(onFilesChange).not.toHaveBeenCalled();
      expect(screen.getAllByText("invoice.pdf")).toHaveLength(1);
    });

    it("rejects more than ten documents", () => {
      const { input, onFilesChange } = setup();

      const files = Array.from(
        { length: 11 },
        (_, index) => createFile(`document-${index}.pdf`)
      );

      fireEvent.change(input, {
        target: { files },
      });

      expect(screen.getByRole("alert").textContent).toBe(
        labels.errors.TOO_MANY_FILES
      );
      expect(onFilesChange).not.toHaveBeenCalled();
    });
  });
}
