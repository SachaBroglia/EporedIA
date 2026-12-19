import { expect, test } from "@playwright/test";

const languages = [
  {
    locale: "it",
    overview: "Panoramica",
    assistant: "Assistente AI",
    documents: "Documenti",
    otherLocale: "en",
    otherLanguage: "English",
    otherDocuments: "Documents",
  },
  {
    locale: "en",
    overview: "Overview",
    assistant: "AI Assistant",
    documents: "Documents",
    otherLocale: "it",
    otherLanguage: "Italiano",
    otherDocuments: "Documenti",
  },
] as const;

for (const language of languages) {
  test.describe(`Navigation (${language.locale})`, () => {
    test("opens the localized dashboard", async ({ page }) => {
      await page.goto(`/${language.locale}`);

      await expect(
        page.getByRole("heading", {
          name: language.overview,
          exact: true,
        })
      ).toBeVisible();

      await expect(page.locator("html")).toHaveAttribute(
        "lang",
        language.locale
      );
    });

    test("navigates between application modules", async ({ page }) => {
      await page.goto(`/${language.locale}`);

      await page.getByRole("link", {
        name: language.assistant,
        exact: true,
      }).click();

      await expect(page).toHaveURL(
        `/${language.locale}/assistant`
      );

      await expect(
        page.getByRole("heading", {
          name: language.assistant,
          exact: true,
        })
      ).toBeVisible();

      await page.getByRole("link", {
        name: language.documents,
        exact: true,
      }).click();

      await expect(page).toHaveURL(
        `/${language.locale}/documents`
      );

      await expect(
        page.getByRole("heading", {
          name: language.documents,
          exact: true,
        })
      ).toBeVisible();

      await page.getByRole("link", {
        name: language.overview,
        exact: true,
      }).click();

      await expect(page).toHaveURL(`/${language.locale}`);
    });

    test("preserves the current page when changing language", async ({
      page,
    }) => {
      await page.goto(`/${language.locale}/documents`);

      await page.getByRole("link", {
        name: language.otherLanguage,
        exact: true,
      }).click();

      await expect(page).toHaveURL(
        `/${language.otherLocale}/documents`
      );

      await expect(
        page.getByRole("heading", {
          name: language.otherDocuments,
          exact: true,
        })
      ).toBeVisible();

      await expect(page.locator("html")).toHaveAttribute(
        "lang",
        language.otherLocale
      );
    });
  });
}
