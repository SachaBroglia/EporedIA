import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";

import AssistantChat from "@/components/assistant-chat";
import { getDictionary } from "@/i18n";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

for (const locale of ["it", "en"] as const) {
  describe(`AssistantChat validation (${locale})`, () => {
    const labels = getDictionary(locale).assistant;

    function setup() {
      const mockFetch = vi.fn<typeof fetch>().mockResolvedValue(
        Response.json({ answer: "Test response" })
      );

      vi.stubGlobal("fetch", mockFetch);

      render(
        <AssistantChat locale={locale} labels={labels} />
      );

      const input = screen.getByRole("textbox", {
        name: labels.question,
      });

      const submit = screen.getByRole("button", {
        name: labels.send,
      });

      const clear = screen.getByRole("button", {
        name: labels.clear,
      });

      return { input, submit, clear, mockFetch };
    }

    it("displays an empty conversation initially", () => {
      const { clear } = setup();

      expect(screen.getByText(labels.empty)).toBeDefined();
      expect(screen.getByRole("log")).toBeDefined();
      expect(clear.hasAttribute("disabled")).toBe(true);
      expect(screen.getByText("0/2000")).toBeDefined();
    });

    it("prevents empty questions", () => {
      const { submit, mockFetch } = setup();

      expect(submit.hasAttribute("disabled")).toBe(true);

      fireEvent.click(submit);

      expect(mockFetch).not.toHaveBeenCalled();
    });

    it("prevents whitespace-only questions", () => {
      const { input, submit, mockFetch } = setup();

      fireEvent.change(input, {
        target: { value: "     " },
      });

      expect(submit.hasAttribute("disabled")).toBe(true);

      fireEvent.click(submit);

      expect(mockFetch).not.toHaveBeenCalled();
    });

    it("accepts exactly 2000 characters", async () => {
      const { input, submit, mockFetch } = setup();

      const question = "a".repeat(2000);

      fireEvent.change(input, {
        target: { value: question },
      });

      expect(input.getAttribute("maxlength")).toBe("2000");
      expect(screen.getByText("2000/2000")).toBeDefined();
      expect(submit.hasAttribute("disabled")).toBe(false);

      fireEvent.click(submit);

      expect(await screen.findByText("Test response")).toBeDefined();
      expect(mockFetch).toHaveBeenCalledTimes(1);
    });

    it("rejects questions exceeding 2000 characters", () => {
      const { input, mockFetch } = setup();

      fireEvent.change(input, {
        target: { value: "a".repeat(2001) },
      });

      const form = input.closest("form");

      if (!form) {
        throw new Error("Chat form not found");
      }

      fireEvent.submit(form);

      expect(mockFetch).not.toHaveBeenCalled();
    });
  });
}
