/** The roadmap uses the close date, includes later pages and falls back as a whole. */
import { test, expect, type Page } from "../../../spine/node_modules/@playwright/test";
import { resolve } from "node:path";

const api = "https://api.github.com/repos/vibery-llc/showtime/**";
async function visit(page: Page, source: string, name: string) {
  await page.goto("/");
  await page.getByRole("link", { name: "See the roadmap" }).click();
  await expect(page.locator("#feedState")).toHaveText(source);
  await page.evaluate(() => document.fonts.ready);
  await expect(page.locator("#feed")).toBeInViewport();
  await page.screenshot({path: resolve(__dirname, "../../../spine/test-results/proof", name + ".png")});
  const heading = await page.locator("#roadmap h2").boundingBox();
  const nav = await page.locator("nav").boundingBox();
  expect(heading!.y).toBeGreaterThanOrEqual(nav!.y + nav!.height);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize()!.width);
}

test("GitHub unavailable uses the saved snapshot and the actual closure date", async ({page}) => {
  await page.route(api, route => route.fulfill({status:403}));
  await visit(page, "Snapshot of GitHub", "landing-snapshot");
  const pilot = page.locator(".m").filter({hasText:"Wednesday pilot"});
  await expect(pilot.locator(".due")).toHaveText("Done Dec 18, 2026");
});

test("load both second pages before filtering pull requests", async ({page}) => {
  await page.route(api, route => {
    const url = new URL(route.request().url());
    const milestones = url.pathname.endsWith("/milestones");
    const second = url.searchParams.get("page") === "2";
    const rows = Array.from({length: second ? 1 : 100}, (_, i) => {
      const number = second ? 101 : i + 1;
      if (milestones) return {number, title:"Milestone " + number, state:"open"};
      if (!second) return {number, pull_request:{}};
      return {number, title:"Second page issue", milestone:{number}, state:"open", labels:[{name:"bug"}]};
    });
    return route.fulfill({json: rows});
  });
  await visit(page, "Live from GitHub", "landing-pagination");
  expect.soft(await page.locator(".m").count()).toBe(101);
  await expect(page.locator(".m").last()).toContainText("Second page issue");
});

test("read the live public tracker on mobile", async ({page}) => {
  test.skip(!process.env.SHOWTIME_LIVE_ROADMAP, "Requires public GitHub access");
  await page.setViewportSize({width:390, height:844});
  await visit(page, "Live from GitHub", "landing-mobile");
  await expect(page.locator(".m li .n").first()).toBeVisible();
});
