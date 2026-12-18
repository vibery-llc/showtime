import { expect, test } from "@playwright/test";

test("an operator can blank the output during PowerPoint conversion", async ({ page }) => {
  let finishImport!: () => void;
  const converting = new Promise<void>(resolve => { finishImport = resolve; });
  let live: number | null = 20;
  const slides = [{ id: 20, title: "Sunday reading", notes: "", body: "Welcome", image: false }];

  await page.route("**/api/presentation**", async route => {
    if (route.request().url().endsWith("/import")) {
      await converting;
    } else if (route.request().method() === "POST") {
      expect(route.request().postDataJSON()).toEqual({ command: "blank" });
      live = null;
    }
    await route.fulfill({ json: { slides, live } });
  });

  try {
    await page.goto("/obs/pages/presentations.html#test-pairing-token");
    await expect(page.getByText("On output: Sunday reading")).toBeVisible();
    await page.getByLabel("Import a PowerPoint").setInputFiles({
      name: "sample.pptx",
      mimeType: "application/octet-stream",
      buffer: Buffer.from("conversion is simulated by the server route"),
    });
    await expect(page.getByRole("status")).toHaveText("Importing PowerPoint…");
    await page.getByRole("button", { name: "Blank output" }).click({ timeout: 1000 });
    await expect(page.getByText("Output blank")).toBeVisible();
    const finished = page.waitForResponse(response => response.url().endsWith("/import"));
    finishImport();
    await finished;
    await expect(page.getByText("Output blank")).toBeVisible();
  } finally {
    finishImport();
  }
});
