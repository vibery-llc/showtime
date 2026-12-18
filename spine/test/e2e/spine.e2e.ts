/**
 * The kit as one program (tools/spine.py): the Stage app with the status strip and its Status,
 * Worship, Presentations and Setup tabs, and the OBS dock page, served the way a browser gets them
 * with a stand-in OBS (tools/fake_obs.py) and a made-up level feed. It never touches a real OBS,
 * audio device or ffmpeg.
 *
 * What it proves:
 * - The app opens with a status strip on every tab that says, in words, whether OBS answers and
 *   what is on air, whether the mixer is heard, whether following is on and which camera is up,
 *   and how many cameras send a picture. A click on it opens the Status tab, which lists each
 *   check and any problem in plain words.
 * - The Worship tab shows the mixer's channels and cameras inside the app, paired with no second
 *   step, and following switched on there moves a camera in OBS.
 * - The Setup tab shows Kit controls, connected to OBS with nothing typed.
 * - When the kit stops, the strip says it cannot reach the kit, and says nothing is wrong once
 *   it is running again.
 * - The OBS dock page, opened from a file as OBS opens it, says the kit is not running when it is
 *   not, and opens the app, paired, by itself once it is.
 * - At 375 and 1440 wide nothing runs off the side.
 *
 * Screenshots land in test-results/proof/ (gitignored): spine-status, spine-worship, spine-setup
 * and spine-dock-down, phone (375) and desktop (1440).
 */
import { expect, test, type Page } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-spine-e2e";
const SIZES = [{ name: "375", width: 375, height: 812 }, { name: "1440", width: 1440, height: 900 }];
const MIXER = {
  mixer: { device: "Test mixer" },
  follow: { thresholdDb: -40, settleSeconds: 0.1, recentSeconds: 30, holdSeconds: 0.3, rest: "Wide" },
  channels: [{ usb: 1, name: "Vocal", where: "centre", camera: "Wide" }, { usb: 2, name: "Keys", where: "left", camera: "Keys" }],
};

type Kit = { origin: string; address: string; token: string; folder: string; obsPort: number; children: ChildProcess[]; spine?: ChildProcess; output: string[] };
const running: Kit[] = [];

function said(child: ChildProcess, pattern: RegExp): Promise<RegExpMatchArray> {
  return new Promise((done, fail) => {
    let output = "";
    const timer = setTimeout(() => fail(new Error("no start line in: " + output)), 20_000);
    const read = (chunk: Buffer) => {
      output += chunk.toString();
      const match = output.match(pattern);
      if (match) { clearTimeout(timer); done(match); }
    };
    child.stdout!.on("data", read);
    child.stderr!.on("data", read);
    child.on("exit", () => fail(new Error("stopped early: " + output)));
  });
}

function stopped(child: ChildProcess): Promise<void> {
  return new Promise((done) => {
    if (child.exitCode !== null || child.signalCode !== null) return done();
    const hard = setTimeout(() => child.kill("SIGKILL"), 5_000);
    child.once("exit", () => { clearTimeout(hard); done(); });
    child.kill();
  });
}

async function startSpine(kit: Kit) {
  const media = join(kit.folder, "media");
  const spine = spawn("python3", ["tools/spine.py", "--port", "0", "--connection-file", join(kit.folder, "connection.js"), "--token-file", join(media, "remote.json"),
    "--mixer-file", join(kit.folder, "mixer.json"), "--feed-file", join(kit.folder, "feed.json"), "--journal-file", join(kit.folder, "journal.jsonl"), "--exit-with-stdin"], { cwd: ROOT });
  kit.children.push(spine);
  kit.spine = spine;
  const keep = (chunk: Buffer) => kit.output.push(chunk.toString());
  spine.stdout!.on("data", keep);
  spine.stderr!.on("data", keep);
  const match = await said(spine, /(http:\/\/127\.0\.0\.1:\d+)\/obs\/pages\/stage\.html#(\S+)/);
  kit.origin = match[1];
  kit.address = match[0];
  kit.token = match[2];
}

async function startKit(): Promise<Kit> {
  const folder = mkdtempSync(join(tmpdir(), "kit-spine-"));
  mkdirSync(join(folder, "media"));
  const kit: Kit = { origin: "", address: "", token: "", folder, obsPort: 0, children: [], output: [] };
  running.push(kit);
  const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD, "--cameras", "Worship cams=Wide,Keys,Desk", "--cameras", "Worship=Worship cams", "--exit-with-stdin"], { cwd: ROOT });
  kit.children.push(obs);
  kit.obsPort = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
  expect(kit.obsPort, "never the real OBS port").not.toBe(4455);
  writeFileSync(join(folder, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port: kit.obsPort, password: PASSWORD })};\n`);
  writeFileSync(join(folder, "mixer.json"), JSON.stringify(MIXER));
  writeFileSync(join(folder, "feed.tmp"), JSON.stringify({ levels: [-120, -10, -120, -120] }));
  renameSync(join(folder, "feed.tmp"), join(folder, "feed.json"));
  await startSpine(kit);
  return kit;
}

test.afterEach(async ({}, testInfo) => {
  while (running.length) {
    const kit = running.pop()!;
    await Promise.all(kit.children.map(stopped));
    // On a failure, what the kit printed and its journal go with the report.
    if (testInfo.status !== testInfo.expectedStatus) {
      await testInfo.attach("spine output", { body: kit.output.join("") });
      try { await testInfo.attach("journal", { body: readFileSync(join(kit.folder, "journal.jsonl"), "utf8") }); } catch {}
    }
    rmSync(kit.folder, { recursive: true, force: true });
  }
});

const fits = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

for (const size of SIZES) {
  test(`at ${size.name} wide: the strip and the Status tab say how the show's parts are, in words`, async ({ page }) => {
    const kit = await startKit();
    await page.setViewportSize(size);
    await page.goto(kit.address);
    const strip = page.locator("#health");
    await expect(strip).toBeVisible();
    await expect(strip).toContainText("OBS: Starting Soon on air", { timeout: 10_000 });
    await expect(strip).toContainText("Mixer heard");
    await expect(strip).toContainText("Following off");
    await expect(page.locator("#tabs [role=tab]")).toHaveText(["Status", "Worship", "Service", "Keys", "Presentations", "Presenter", "Plan", "Setup"]);
    await strip.click();
    await expect(page.locator("#tab-status")).toHaveAttribute("aria-selected", "true");
    await expect(page.locator("#checks li")).not.toHaveCount(0);
    await expect(page.locator("#checks")).toContainText("Mixer heard");
    await expect(page.locator("#checks")).toContainText("Test mixer, 4 channels.");
    expect(await fits(page)).toBe(true);
    await page.screenshot({ path: `${PROOF}/spine-status-${size.name}.png`, fullPage: true });
  });

  test(`at ${size.name} wide: the Worship tab is the mixer, inside the app and paired`, async ({ page }) => {
    const kit = await startKit();
    await page.setViewportSize(size);
    await page.goto(kit.address);
    await page.locator("#tab-worship").click();
    const worship = page.frameLocator("#worship-frame");
    await expect(worship.locator("#channels .card")).toHaveCount(4, { timeout: 10_000 });
    await expect(worship.locator("#pair")).toBeHidden();
    await worship.locator("#switch").click();
    await expect(worship.locator("#switch")).toHaveText("Following is on");
    await expect(page.locator("#health")).toContainText("Following: Keys", { timeout: 10_000 });
    expect(await fits(page)).toBe(true);
    await page.screenshot({ path: `${PROOF}/spine-worship-${size.name}.png`, fullPage: true });
  });
}

test("the Setup tab is Kit controls, connected to OBS with nothing typed", async ({ page }) => {
  const kit = await startKit();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(kit.address);
  await page.locator("#tab-setup").click();
  const setup = page.frameLocator("#setup-frame");
  await expect(setup.locator("details").first()).toBeVisible({ timeout: 10_000 });
  await expect(setup.locator("#status")).toContainText(/Connected/i, { timeout: 10_000 });
  await expect(page.locator("#setup-note")).toBeHidden();
  await page.screenshot({ path: `${PROOF}/spine-setup-1440.png`, fullPage: true });
});

test("when the kit stops the strip says so, and it recovers when the kit is back", async ({ page }) => {
  const kit = await startKit();
  await page.goto(kit.address);
  await expect(page.locator("#health")).toContainText("Mixer heard", { timeout: 10_000 });
  await stopped(kit.spine!);
  await expect(page.locator("#health")).toContainText("Cannot reach the kit", { timeout: 10_000 });
  const port = Number(new URL(kit.origin).port);
  const media = join(kit.folder, "media");
  const again = spawn("python3", ["tools/spine.py", "--port", String(port), "--connection-file", join(kit.folder, "connection.js"), "--token-file", join(media, "remote.json"),
    "--mixer-file", join(kit.folder, "mixer.json"), "--feed-file", join(kit.folder, "feed.json"), "--journal-file", join(kit.folder, "journal.jsonl"), "--exit-with-stdin"], { cwd: ROOT });
  kit.children.push(again);
  await said(again, /stage\.html#/);
  await expect(page.locator("#health")).toContainText("Mixer heard", { timeout: 10_000 });
});

test("the OBS dock page says the kit is not running, then opens the app by itself once it is", async ({ page }) => {
  const kit = await startKit();
  // The dock page reads media/server.js beside it, as it does in the kit folder.
  copyFileSync(join(ROOT, "obs/pages/dock.html"), join(kit.folder, "dock.html"));
  await stopped(kit.spine!);
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(pathToFileURL(join(kit.folder, "dock.html")).href);
  await expect(page.locator("#title")).toHaveText("Streamer Kit is not running", { timeout: 10_000 });
  await expect(page.locator("#how")).toContainText("Open Streamer Kit");
  await page.screenshot({ path: `${PROOF}/spine-dock-down-375.png`, fullPage: true });
  const port = Number(new URL(kit.origin).port);
  const again = spawn("python3", ["tools/spine.py", "--port", String(port), "--connection-file", join(kit.folder, "connection.js"), "--token-file", join(kit.folder, "media", "remote.json"),
    "--mixer-file", join(kit.folder, "mixer.json"), "--feed-file", join(kit.folder, "feed.json"), "--journal-file", join(kit.folder, "journal.jsonl"), "--exit-with-stdin"], { cwd: ROOT });
  kit.children.push(again);
  await page.waitForURL(/127\.0\.0\.1:\d+\/obs\/pages\/stage\.html\?dock=1/, { timeout: 15_000 });
  await expect(page.locator("#health")).toContainText("Mixer heard", { timeout: 10_000 });
  await expect(page.locator("#pair")).toBeHidden();
});
