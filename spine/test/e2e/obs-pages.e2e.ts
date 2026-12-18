/**
 * The kit's OBS scene and overlay pages (obs/pages/), opened the way OBS opens them.
 *
 * What it proves:
 * - Every page takes Hope Digital Missions' look by default: its navy ground, gold accent,
 *   Hanken Grotesk for text and Newsreader for headings.
 * - Watch / Discuss, the Prompt overlay and the run sheet show the streamer's own words from the
 *   address, and no page asks for any file outside the kit or takes any look but Hope's.
 * - Kit controls offers the Watch / Discuss fields, wired to the Prompt overlay as well.
 *
 * Screenshots land in test-results/proof/ (gitignored) as a side effect.
 */
import { expect, test, type Page } from "@playwright/test";

const PROOF = "test-results/proof";
const PAGES = "../obs/pages/";

test.use({ viewport: { width: 1920, height: 1080 }, reducedMotion: "reduce" });

function watchErrors(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  return errors;
}

const look = (page: Page, selector: string) =>
  page.evaluate((sel) => {
    const root = getComputedStyle(document.documentElement);
    return {
      look: document.documentElement.dataset.look,
      ground: root.getPropertyValue("--ground").trim(),
      brand: root.getPropertyValue("--brand").trim(),
      text: getComputedStyle(document.body).fontFamily,
      heading: getComputedStyle(document.querySelector(sel)!).fontFamily,
    };
  }, selector);

test("the scene pages take Hope's look", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto(PAGES + "starting-soon.html?title=Sunday+stream&minutes=5");
  await page.evaluate(() => document.fonts.ready);
  expect(await look(page, ".display")).toEqual({
    look: "hope", ground: "#0c1f44", brand: "#dfb762",
    text: expect.stringContaining("Hanken Grotesk"), heading: expect.stringContaining("Newsreader"),
  });
  expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgb(12, 31, 68)");
  expect(await page.evaluate(() => [...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family.replace(/"/g, "")).sort()))
    .toEqual(["Hanken Grotesk", "Newsreader"]);
  await page.screenshot({ path: `${PROOF}/obs-starting-soon.png` });

  for (const name of ["host", "break", "closing", "safe", "lower-third", "stream-alert", "run-sheet", "gameplay", "screen-share", "placeholder"]) {
    await page.goto(PAGES + name + ".html");
    expect(await page.evaluate(() => document.documentElement.dataset.look), name).toBe("hope");
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--brand").trim()), name).toBe("#dfb762");
  }
  expect(errors).toEqual([]);
});

test("Watch / Discuss and the Prompt overlay show the streamer's own words", async ({ page }) => {
  const errors = watchErrors(page);
  const asked: string[] = [];
  page.on("request", (request) => asked.push(new URL(request.url()).pathname));
  await page.goto(PAGES + "watch-discuss.html");
  await expect(page.locator(".wd-title")).toHaveText("Your clip’s title");
  await expect(page.locator(".wd-question")).toHaveText("What stood out to you about this scene?");
  await page.screenshot({ path: `${PROOF}/obs-watch-discuss.png` });
  await page.goto(PAGES + "watch-discuss.html?meta=Clip&title=Our+story&ref=Luke+15&question=Who+do+you+see+yourself+as%3F");
  await expect(page.locator(".wd-title")).toHaveText("Our story");
  await expect(page.locator(".wd-question")).toHaveText("Who do you see yourself as?");

  await page.goto(PAGES + "discussion-prompt.html");
  await expect(page.locator(".prompt .eyebrow")).toHaveText("Let’s talk");
  await expect(page.locator(".prompt__ref")).toBeHidden();
  await page.goto(PAGES + "run-sheet.html?current=1");
  await expect(page.locator(".run__title").first()).toHaveText("Welcome");
  // Only Hope's look exists: a look asked for in the address that is not Stage changes nothing.
  await page.goto(PAGES + "starting-soon.html?look=neon");
  expect(await page.evaluate(() => document.documentElement.dataset.look)).toBe("hope");
  expect(errors).toEqual([]);
  // Kit controls too. (It cannot reach OBS here and has no connection file, so its own errors are expected.)
  await page.goto(PAGES + "controls.html");
  await expect(page.locator("#sections summary").first()).toBeVisible();
  expect(asked.filter((path) => !/\/(obs\/pages\/|kit\.config\.js)/.test(path)), "every file a page asks for is the kit's own").toEqual([]);
});

test("Kit controls offers the Watch / Discuss fields", async ({ page }) => {
  // The dock cannot reach OBS here, so its connection error is expected; the form is still drawn.
  await page.setViewportSize({ width: 420, height: 1400 });
  await page.goto(PAGES + "controls.html");
  const sections = page.locator("#sections summary");
  await expect(sections.filter({ hasText: /^Watch \/ Discuss$/ })).toHaveCount(1);
  await expect(page.locator('[data-param="question"][data-source="Watch / Discuss page"]')).toHaveAttribute("data-also", "LT: Prompt page");
  expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgb(12, 31, 68)");
  await page.locator("#sections details").nth(3).evaluate((d) => { (d as HTMLDetailsElement).open = true; });
  await page.screenshot({ path: `${PROOF}/obs-kit-controls.png` });
});
