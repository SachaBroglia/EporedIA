import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import { getDictionary } from "../src/i18n";

async function selectDocument(page: Page) {
  await page.locator(
    'input[type="file"][multiple]'
  ).setInputFiles({
    name: "invoice.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("Synthetic document for UI testing"),
  });
}

for (const locale of ["it", "en"] as const) {
  test.describe(`Document intelligence (${locale})`, () => {
    const labels = getDictionary(locale).documents;

    const question =
      locale === "it"
        ? "Qual è il totale della fattura?"
        : "What is the invoice total?";

    test("requires a question and a selected document", async ({
      page,
    }) => {
      await page.goto(`/${locale}/documents`);

      const submit = page.getByRole("button", {
        name: labels.ask,
      });

      await expect(submit).toBeDisabled();

      await page.getByRole("textbox").fill(question);
      await expect(submit).toBeDisabled();

      await selectDocument(page);
      await expect(page.getByText("invoice.pdf")).toBeVisible();
      await expect(submit).toBeEnabled();

      await page.getByRole("button", {
        name: labels.removeFile.replace("{filename}", "invoice.pdf"),
      }).click();

      await expect(page.getByText("invoice.pdf")).toHaveCount(0);
      await expect(submit).toBeDisabled();
    });

    test("displays the RAG answer and expandable citation", async ({
      page,
    }) => {
      const answer =
        locale === "it" ? "EUR 3.050,00" : "EUR 3,050.00";

      await page.route("**/api/rag/ask", async (route) => {
        await route.fulfill({
          status: 200,
          json: {
            answer,
            citations: [
              {
                source_id: "S1",
                document_id: "synthetic-001",
                filename: "invoice.pdf",
                page_number: 1,
                chunk_index: 1,
                score: 0.85,
                text: "Synthetic invoice excerpt",
              },
            ],
            insufficient_information: false,
            language: locale,
          },
        });
      });

      await page.goto(`/${locale}/documents`);
      await selectDocument(page);
      await page.getByRole("textbox").fill(question);

      await page.getByRole("button", {
        name: labels.ask,
      }).click();

      await expect(page.getByText(answer)).toBeVisible();

      await expect(
        page.getByText(`${labels.page} 1 · S1`)
      ).toBeVisible();

      const excerpt = page.getByText(
        "Synthetic invoice excerpt",
        { exact: true }
      );

      await expect(excerpt).toBeHidden();

      await page.locator("details summary").click();

      await expect(excerpt).toBeVisible();
    });

    test("handles insufficient information", async ({ page }) => {
      const answer =
        locale === "it"
          ? "Informazioni insufficienti."
          : "Insufficient information.";

      await page.route("**/api/rag/ask", async (route) => {
        await route.fulfill({
          status: 200,
          json: {
            answer,
            citations: [],
            insufficient_information: true,
            language: locale,
          },
        });
      });

      await page.goto(`/${locale}/documents`);
      await selectDocument(page);
      await page.getByRole("textbox").fill(question);

      await page.getByRole("button", {
        name: labels.ask,
      }).click();

      await expect(page.getByText(answer)).toBeVisible();
      await expect(page.locator("details")).toHaveCount(0);

      await expect(
        page.getByText(labels.verificationNotice)
      ).toHaveCount(0);
    });
  });
}
