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
  describe(`Assistant resilience (${locale})`, () => {
    const labels = getDictionary(locale).assistant;

    const question =
      locale === "it"
        ? "Che cos'è un ordine di acquisto?"
        : "What is a purchase order?";

    function setup() {
      const mockFetch = vi.fn<typeof fetch>();

      vi.stubGlobal("fetch", mockFetch);

      render(
        <AssistantChat locale={locale} labels={labels} />
      );

      const input = screen.getByRole("textbox");

      const submit = screen.getByRole("button", {
        name: labels.send,
      });

      fireEvent.change(input, {
        target: { value: question },
      });

      return { mockFetch, input, submit };
    }

    it("prevents simultaneous requests", async () => {
      const { mockFetch, input, submit } = setup();

      let resolveRequest!: (response: Response) => void;

      const pendingResponse = new Promise<Response>((resolve) => {
        resolveRequest = resolve;
      });

      mockFetch.mockReturnValue(pendingResponse);

      const form = input.closest("form");

      if (!form) {
        throw new Error("Chat form not found");
      }

      fireEvent.submit(form);
      fireEvent.submit(form);

      expect(mockFetch).toHaveBeenCalledTimes(1);
      expect(submit.hasAttribute("disabled")).toBe(true);
      expect(input.hasAttribute("disabled")).toBe(true);

      expect(screen.getByRole("status").textContent).toBe(
        labels.loading
      );

      resolveRequest(
        Response.json({ answer: "Test response" })
      );

      await screen.findByText("Test response");

      expect(input.hasAttribute("disabled")).toBe(false);
      expect(screen.queryByRole("status")).toBeNull();
    });

    it("handles network failures", async () => {
      const { mockFetch, submit } = setup();

      mockFetch.mockRejectedValue(
        new TypeError("Network connection failed")
      );

      fireEvent.click(submit);

      const alert = await screen.findByRole("alert");

      expect(alert.textContent).toBe(labels.error);
      expect(screen.getByDisplayValue(question)).toBeDefined();
      expect(submit.hasAttribute("disabled")).toBe(false);
      expect(screen.queryByRole("status")).toBeNull();
    });

    it.each([
      ["malformed JSON", "{invalid"],
      ["missing answer", "{}"],
      ["whitespace answer", '{"answer":"   "}'],
      ["numeric answer", '{"answer":123}'],
    ])(
      "rejects a response with %s",
      async (_description, body) => {
        const { mockFetch, submit } = setup();

        mockFetch.mockResolvedValue(
          new Response(body, {
            status: 200,
            headers: {
              "Content-Type": "application/json",
            },
          })
        );

        fireEvent.click(submit);

        const alert = await screen.findByRole("alert");

        expect(alert.textContent).toBe(labels.error);
        expect(screen.getByDisplayValue(question)).toBeDefined();
        expect(submit.hasAttribute("disabled")).toBe(false);
        expect(screen.queryByRole("status")).toBeNull();
      }
    );
  });
}
