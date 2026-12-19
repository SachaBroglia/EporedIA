import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";

import AssistantChat from "@/components/assistant-chat";
import { getDictionary } from "@/i18n";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

for (const locale of ["it", "en"] as const) {
  describe(`Assistant responses (${locale})`, () => {
    const labels = getDictionary(locale).assistant;

    const question =
      locale === "it"
        ? "Che cos'è una fattura?"
        : "What is an invoice?";

    const answer =
      locale === "it"
        ? "Una fattura è un documento commerciale."
        : "An invoice is a commercial document.";

    function setup(response: Response) {
      const mockFetch = vi.fn<typeof fetch>()
        .mockResolvedValue(response);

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

      fireEvent.click(submit);

      return { mockFetch, input, submit };
    }

    it("sends the correct question and language", async () => {
      const { mockFetch } = setup(
        Response.json({ answer })
      );

      await screen.findByText(answer);

      expect(mockFetch).toHaveBeenCalledTimes(1);

      const [url, options] = mockFetch.mock.calls[0];

      expect(url).toBe("/api/generate");
      expect(options?.method).toBe("POST");

      expect(options?.headers).toEqual({
        "Content-Type": "application/json",
      });

      expect(JSON.parse(String(options?.body))).toEqual({
        prompt: question,
        language: locale,
      });
    });

    it("displays the question and AI response", async () => {
      const { input } = setup(
        Response.json({ answer })
      );

      const log = screen.getByRole("log");

      expect(
        await within(log).findByText(answer)
      ).toBeDefined();

      expect(
        within(log).getByText(question)
      ).toBeDefined();

      expect(
        within(log).getByText(labels.user)
      ).toBeDefined();

      expect(
        within(log).getByText("EporedIA")
      ).toBeDefined();

      expect((input as HTMLTextAreaElement).value).toBe("");
      expect(screen.queryByRole("alert")).toBeNull();
    });

    it("clears the conversation history", async () => {
      setup(Response.json({ answer }));

      await screen.findByText(answer);

      const clear = screen.getByRole("button", {
        name: labels.clear,
      });

      expect(clear.hasAttribute("disabled")).toBe(false);

      fireEvent.click(clear);

      expect(screen.queryByText(answer)).toBeNull();
      expect(screen.queryByText(question)).toBeNull();
      expect(screen.getByText(labels.empty)).toBeDefined();
      expect(clear.hasAttribute("disabled")).toBe(true);
    });

    it.each([502, 503, 504])(
      "handles HTTP error %i",
      async (status) => {
        const { submit } = setup(
          Response.json(
            { error: "SERVICE_ERROR" },
            { status }
          )
        );

        const alert = await screen.findByRole("alert");

        const expectedMessage =
          status === 504
            ? labels.timeout
            : labels.unavailable;

        expect(alert.textContent).toBe(expectedMessage);

        expect(
          screen.getByDisplayValue(question)
        ).toBeDefined();

        expect(submit.hasAttribute("disabled")).toBe(false);
        expect(screen.queryByRole("status")).toBeNull();
      }
    );
  });
}
