import { expect, test } from "@playwright/test";

import { getDictionary } from "../src/i18n";

test.use({
  viewport: {
    width: 390,
    height: 844,
  },
  isMobile: true,
  hasTouch: true,
});

for (const locale of ["it", "en"] as const) {
  test.describe(`Mobile interface (${locale})`, () => {
    const dictionary = getDictionary(locale);

    test("opens the mobile menu and navigates to documents", async ({
      page,
    }) => {
      await page.goto(`/${locale}`);

      const menu = page.getByRole("button", {
        name: "Menu",
        exact: true,
      });

      const documents = page.getByRole("link", {
        name: dictionary.navigation.documents,
        exact: true,
      });

      await expect(menu).toBeVisible();
      await expect(menu).toHaveAttribute("aria-expanded", "false");
      await expect(documents).toBeHidden();

      await menu.click();

      await expect(menu).toHaveAttribute("aria-expanded", "true");
      await expect(documents).toBeVisible();

      await documents.click();

      await expect(page).toHaveURL(`/${locale}/documents`);
      await expect(menu).toHaveAttribute("aria-expanded", "false");
    });

    test("supports mobile image acquisition without page overflow", async ({
      page,
    }) => {
      await page.goto(`/${locale}/documents`);

      const labels = dictionary.documents;

      await expect(
        page.getByRole("button", {
          name: labels.takePhoto,
        })
      ).toBeVisible();

      const camera = page.locator(
        'input[type="file"][capture="environment"]'
      );

      await expect(camera).toHaveCount(1);

      await camera.setInputFiles({
        name: "photo.png",
        mimeType: "image/png",
        buffer: Buffer.from(
          "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a2ioAAAAASUVORK5CYII=",
          "base64"
        ),
      });

      await expect(page.getByText("photo.png")).toBeVisible();

      const fitsViewport = await page.evaluate(() => {
        return document.documentElement.scrollWidth <=
          document.documentElement.clientWidth;
      });

      expect(fitsViewport).toBe(true);
    });
  });
}
