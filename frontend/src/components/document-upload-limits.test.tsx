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

const MIB = 1024 * 1024;

function createFile(name: string, size: number) {
  const file = new File(["Synthetic document"], name, {
    type: "application/pdf",
  });

  Object.defineProperty(file, "size", {
    value: size,
  });

  return file;
}

for (const locale of ["it", "en"] as const) {
  describe(`Document upload limits (${locale})`, () => {
    const labels = getDictionary(locale).documents;

    function selectFiles(files: File[]) {
      const onFilesChange = vi.fn();

      const { container } = render(
        <DocumentUploader
          locale={locale}
          labels={labels}
          files={[]}
          onFilesChange={onFilesChange}
        />
      );

      const input = container.querySelector<HTMLInputElement>(
        'input[type="file"][multiple]'
      );

      if (!input) {
        throw new Error("File input not found");
      }

      fireEvent.change(input, {
        target: { files },
      });

      return onFilesChange;
    }

    it("accepts exactly ten documents", () => {
      const files = Array.from(
        { length: 10 },
        (_, index) => createFile(`document-${index}.pdf`, 1024)
      );

      const onFilesChange = selectFiles(files);

      expect(onFilesChange).toHaveBeenCalledWith(files);
      expect(screen.queryByRole("alert")).toBeNull();
    });

    it("accepts exactly 10 MiB per file", () => {
      const files = [createFile("invoice.pdf", 10 * MIB)];

      const onFilesChange = selectFiles(files);

      expect(onFilesChange).toHaveBeenCalledWith(files);
      expect(screen.queryByRole("alert")).toBeNull();
    });

    it("rejects a file exceeding 10 MiB by one byte", () => {
      const files = [createFile("invoice.pdf", 10 * MIB + 1)];

      const onFilesChange = selectFiles(files);

      expect(onFilesChange).not.toHaveBeenCalled();
      expect(screen.getByRole("alert").textContent).toBe(
        labels.errors.UPLOAD_TOO_LARGE
      );
    });

    it("accepts exactly 25 MiB in total", () => {
      const files = [
        createFile("first.pdf", 10 * MIB),
        createFile("second.pdf", 10 * MIB),
        createFile("third.pdf", 5 * MIB),
      ];

      const onFilesChange = selectFiles(files);

      expect(onFilesChange).toHaveBeenCalledWith(files);
      expect(screen.queryByRole("alert")).toBeNull();
    });

    it("rejects a total exceeding 25 MiB by one byte", () => {
      const files = [
        createFile("first.pdf", 10 * MIB),
        createFile("second.pdf", 10 * MIB),
        createFile("third.pdf", 5 * MIB + 1),
      ];

      const onFilesChange = selectFiles(files);

      expect(onFilesChange).not.toHaveBeenCalled();
      expect(screen.getByRole("alert").textContent).toBe(
        labels.errors.UPLOAD_TOO_LARGE
      );
    });
  });
}
