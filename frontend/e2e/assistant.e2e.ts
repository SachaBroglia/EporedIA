import { expect, test } from "@playwright/test";

const languages = [
  {
    locale: "it",
    send: "Invia",
    clear: "Cancella cronologia",
    question: "Che cos'è una fattura?",
    answer: "Una fattura è un documento commerciale.",
    empty: "Scrivi una domanda per iniziare.",
    timeout: "Tempo di risposta superato. Riprova.",
  },
  {
    locale: "en",
    send: "Send",
    clear: "Clear history",
    question: "What is an invoice?",
    answer: "An invoice is a commercial document.",
    empty: "Write a question to get started.",
    timeout: "The request timed out. Please try again.",
  },
] as const;

for (const language of languages) {
  test.describe(`AI assistant (${language.locale})`, () => {
    test("submits a question and displays the response", async ({
      page,
    }) => {
      await page.route("**/api/generate", async (route) => {
        await route.fulfill({
          status: 200,
          json: { answer: language.answer },
        });
      });

      await page.goto(`/${language.locale}/assistant`);

      const input = page.getByRole("textbox");
      const send = page.getByRole("button", {
        name: language.send,
      });

      await expect(send).toBeDisabled();
      await input.fill(language.question);

      const [request] = await Promise.all([
        page.waitForRequest((request) =>
          request.url().endsWith("/api/generate") &&
          request.method() === "POST"
        ),
        send.click(),
      ]);

      expect(request.postDataJSON()).toEqual({
        prompt: language.question,
        language: language.locale,
      });

      await expect(
        page.getByRole("log").getByText(language.answer)
      ).toBeVisible();

      await expect(input).toHaveValue("");
    });

    test("clears the conversation history", async ({ page }) => {
      await page.route("**/api/generate", async (route) => {
        await route.fulfill({
          status: 200,
          json: { answer: language.answer },
        });
      });

      await page.goto(`/${language.locale}/assistant`);

      await page.getByRole("textbox").fill(language.question);
      await page.getByRole("button", {
        name: language.send,
      }).click();

      await expect(
        page.getByText(language.answer)
      ).toBeVisible();

      await page.getByRole("button", {
        name: language.clear,
      }).click();

      await expect(
        page.getByText(language.answer)
      ).toHaveCount(0);

      await expect(
        page.getByText(language.empty)
      ).toBeVisible();
    });

    test("allows retry after a timeout", async ({ page }) => {
      let attempts = 0;

      await page.route("**/api/generate", async (route) => {
        attempts += 1;

        if (attempts === 1) {
          await route.fulfill({
            status: 504,
            json: { error: "REQUEST_TIMEOUT" },
          });
        } else {
          await route.fulfill({
            status: 200,
            json: { answer: language.answer },
          });
        }
      });

      await page.goto(`/${language.locale}/assistant`);

      const input = page.getByRole("textbox");
      const send = page.getByRole("button", {
        name: language.send,
      });

      await input.fill(language.question);
      await send.click();

      await expect(page.locator("form").getByRole("alert")).toHaveText(
        language.timeout
      );

      await expect(input).toHaveValue(language.question);
      await expect(send).toBeEnabled();

      await send.click();

      await expect(
        page.getByText(language.answer)
      ).toBeVisible();

      await expect(page.locator("form").getByRole("alert")).toHaveCount(0);
      expect(attempts).toBe(2);
    });
  });
}
