/**
 * The Gameplay scene page and the camera frame page (obs/pages/) at OBS's 1920 x 1080.
 *
 * What it proves:
 * - By default Gameplay's camera window is 448 x 252 at 1376, 748 and the tag is 80px
 *   from the top, where the scene collection places the Camera item.
 * - With ?cam=off the page draws no camera window, and the tag stays where it was.
 *   Any other ?cam= value changes nothing.
 * - camera-frame.html is a ring round the whole page in the look's brand colour, with a
 *   clear middle, so a camera under it shows through.
 * - camera-mask.png is 1920 x 1080.
 * - Neither page logs a script error.
 *
 * Screenshots go to test-results/ (not committed).
 */
import { expect, test, type Page } from "@playwright/test";

const page1080 = { viewport: { width: 1920, height: 1080 } };

test.use(page1080);

function watchErrors(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  return errors;
}

for (const address of ["/obs/pages/gameplay.html?cam=off", "/obs/pages/gameplay.html?title=Raid+night&cam=off", "/obs/pages/camera-frame.html"]) {
  test(`${address} loads without a script error`, async ({ page }) => {
    const errors = watchErrors(page);
    await page.goto(address);
    await page.waitForLoadState("load");
    expect(errors).toEqual([]);
    if (address.includes("title=")) {
      await expect(page.locator(".tag")).toContainText("Raid night");
      await expect(page.locator(".window")).toBeHidden();
    }
  });
}

async function boxes(page) {
  const cam = await page.locator(".window").boundingBox();
  const tag = await page.locator(".tag").boundingBox();
  return { cam: cam!, tag: tag! };
}

test("default layout matches the scene collection", async ({ page }) => {
  await page.goto("/obs/pages/gameplay.html");
  const { cam, tag } = await boxes(page);
  expect(cam).toEqual({ x: 1376, y: 748, width: 448, height: 252 });
  expect(tag.y).toBe(80);
  expect(tag.x).toBe(96);
  await page.screenshot({ path: "test-results/obs-gameplay-default.proof.png" });
});

test("?cam=off leaves the camera window out", async ({ page }) => {
  await page.goto("/obs/pages/gameplay.html?cam=off");
  await expect(page.locator(".window")).toBeHidden();
  const tag = (await page.locator(".tag").boundingBox())!;
  expect(tag.y).toBe(80);
  expect(tag.x).toBe(96);
  await page.screenshot({ path: "test-results/obs-gameplay-cam-off.proof.png" });
});

test("an unknown cam value changes nothing", async ({ page }) => {
  await page.goto("/obs/pages/gameplay.html?cam=left");
  const { cam, tag } = await boxes(page);
  expect(cam.y).toBe(748);
  expect(tag.y).toBe(80);
});

test("the camera frame page is a ring with a clear middle", async ({ page }) => {
  await page.goto("/obs/pages/camera-frame.html");
  const frame = page.locator(".cam-frame");
  expect(await frame.boundingBox()).toEqual({ x: 0, y: 0, width: 1920, height: 1080 });
  const style = await frame.evaluate((el) => {
    const cs = getComputedStyle(el);
    const brand = getComputedStyle(document.documentElement).getPropertyValue("--brand").trim();
    return { shadow: cs.boxShadow, radius: cs.borderTopLeftRadius, background: cs.backgroundColor, brand };
  });
  expect(style.shadow).toContain("17px");
  expect(style.shadow).toContain("inset");
  expect(style.radius).toBe("137px");
  expect(style.background).toBe("rgba(0, 0, 0, 0)");
  expect(style.brand).toBe("#dfb762");
  expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgba(0, 0, 0, 0)");
  await page.screenshot({ path: "test-results/obs-camera-frame.proof.png", omitBackground: true });
});

test("the camera mask is the size of the scene", async ({ request }) => {
  const res = await request.get("/obs/pages/camera-mask.png");
  expect(res.ok()).toBe(true);
  const png = await res.body();
  expect(png.readUInt32BE(16)).toBe(1920);
  expect(png.readUInt32BE(20)).toBe(1080);
});
