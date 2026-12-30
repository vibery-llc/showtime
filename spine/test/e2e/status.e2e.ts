/**
 * The one app: the top bar every station shares (obs/pages/topbar.js), the Status station
 * (obs/pages/status.html) and the state behind them (tools/station.py), served by tools/spine.py
 * with a stand-in OBS (tools/fake_obs.py) that says a stream has been running for ten minutes.
 * It never touches a real OBS, audio device or MIDI port.
 *
 * What it proves:
 * - Every station page carries the same top bar, with its own station marked.
 * - Status lists a stream nobody has watched as needing a person, and "I watched it" clears it.
 * - The before-going-live list is ticked by hand and kept when the page is opened again.
 * - Switching to Practice leaves the stream running. The shared mode follows station changes.
 * - Next service item on Cameras moves the top bar on every station, and Presenter opens the item
 *   that goes with it, without putting anything on the screens, and starts on it when opened again
 *   even with an earlier item still on screen.
 * - Space on the bar's buttons presses them; it does not take a Presenter slide.
 * - A service move made while a Presenter dialog is open is applied when it closes.
 * - Next armed for one part is refused, not applied to another, if the service moves first.
 *
 * Screenshots land in test-results/proof/: status-1440, status-375, presenter-follows-1440.
 */
import { expect, test, type Page } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-status-e2e";
const children: ChildProcess[] = [];
let folder = "";

function said(child: ChildProcess, pattern: RegExp): Promise<RegExpMatchArray> {
  return new Promise((done, fail) => {
    let output = "";
    const timer = setTimeout(() => fail(new Error("no start line in: " + output)), 20_000);
    const read = (chunk: Buffer) => { output += chunk.toString(); const m = output.match(pattern); if (m) { clearTimeout(timer); done(m); } };
    child.stdout!.on("data", read);
    child.stderr!.on("data", read);
  });
}

async function start(holdHealth = false): Promise<{ base: string; token: string }> {
  folder = mkdtempSync(join(tmpdir(), "kit-status-"));
  mkdirSync(join(folder, "media"));
  const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD, "--studio", "--pictures", "--streaming", "600",
    "--cameras", "Worship cams=Wide,Keys", "--cameras", "Worship=Worship cams", "--exit-with-stdin"], { cwd: ROOT });
  children.push(obs);
  const port = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
  writeFileSync(join(folder, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port, password: PASSWORD })};\n`);
  writeFileSync(join(folder, "mixer.json"), JSON.stringify({
    mixer: { device: "Test mixer" }, cameraScene: "Worship cams",
    follow: { thresholdDb: -40, settleSeconds: 0.1, recentSeconds: 30, holdSeconds: 0.3, rest: "Wide", auto: false },
    cameras: { Wide: "the whole room", Keys: "close on the keys" },
    channels: [{ usb: 1, name: "Vocal", where: "centre", camera: "Wide" }],
  }));
  const show = JSON.parse(readFileSync(join(ROOT, "obs/show.example.json"), "utf8"));
  show.profile.title = "Sunday, 10 AM";
  delete show.timing;
  show.keys = []; show.scenes = [];
  show.plan = [
    { itemId: "welcome", title: "Welcome", kind: "talk", durationSeconds: 180, scene: "Host" },
    { itemId: "worship", title: "Worship set", kind: "worship", durationSeconds: 1200, scene: "Worship" },
    { itemId: "closing", title: "Closing", kind: "talk", durationSeconds: 120, scene: "Closing" },
  ];
  writeFileSync(join(folder, "media/show.json"), JSON.stringify(show));
  writeFileSync(join(folder, "feed.tmp"), JSON.stringify({ levels: [-120] }));
  renameSync(join(folder, "feed.tmp"), join(folder, "feed.json"));
  // Hold only the first health poll. The server still produces its own startup view.
  const entry = holdHealth ? ["-c", `
import sys, pathlib
sys.path.insert(0, "tools")
import spine
poll = spine.Spine._looks
def wait_for_first_reading(self):
    while not pathlib.Path(gate).exists():
        if self.stopping.wait(.05): return
    poll(self)
gate = sys.argv.pop(1)
spine.Spine._looks = wait_for_first_reading
sys.exit(spine.main())
`, join(folder, "health-ready")] : ["tools/spine.py"];
  const spine = spawn("python3", [...entry, "--port", "0", "--no-midi", "--connection-file", join(folder, "connection.js"), "--token-file", join(folder, "media/remote.json"),
    "--show-file", join(folder, "media/show.json"), "--run-file", join(folder, "run.json"),
    "--mixer-file", join(folder, "mixer.json"), "--feed-file", join(folder, "feed.json"), "--journal-file", join(folder, "journal.jsonl"), "--exit-with-stdin"], { cwd: ROOT });
  children.push(spine);
  const m = await said(spine, /(http:\/\/127\.0\.0\.1:\d+)\/obs\/pages\/stage\.html#(\S+)/);
  return { base: `${m[1]}/obs/pages/`, token: m[2] };
}

async function presenterAdd(page: Page, base: string, token: string, title: string) {
  const answer = await page.request.post(base.replace("/obs/pages/", "/api/presenter"), {
    headers: { "X-Kit-Token": token, "Content-Type": "application/json" },
    data: { command: "service.add", type: "text", title, text: title + " words" },
  });
  expect(answer.status()).toBe(200);
}

test.afterEach(async () => {
  for (const child of children.splice(0)) child.kill();
  if (folder) rmSync(folder, { recursive: true, force: true });
});

test("Status asks only for what needs a person, and the top bar ties the stations together", async ({ page }) => {
  const { base, token } = await start();
  await presenterAdd(page, base, token, "Welcome");
  await presenterAdd(page, base, token, "Worship set");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}status.html#${token}`);

  // The shared top bar, with Status marked.
  const nav = page.locator("#showtime-bar nav a");
  await expect(nav).toHaveText(["Cameras", "Presenter", "Tracks", "Levels", /^Status/]);
  await expect(page.locator('#showtime-bar nav a[aria-current="page"]')).toContainText("Status");
  await expect(page.locator("#stb-stream")).toHaveText("ON AIR", { timeout: 10_000 });

  // A stream nobody has watched needs a person; the rest is one quiet line each.
  const stream = page.locator('[data-need="stream-unconfirmed"]');
  await expect(stream).toContainText("Stream out: not confirmed", { timeout: 10_000 });
  await expect(page.locator("#rows")).toContainText("StreamingOn air · 10 min");
  await expect(page.locator("#rows")).toContainText("OBSConnected");
  await page.screenshot({ path: `${PROOF}/status-1440.png`, fullPage: true });
  await page.locator("#watched").click();
  await expect(stream).toHaveCount(0);

  // The before-going-live list is kept when the page is opened again.
  await page.getByLabel("Recording is on").check();
  await expect(page.locator("#checks-left")).toHaveText("6 of 7 still to check today.");
  await page.reload();
  await expect(page.getByLabel("Recording is on")).toBeChecked({ timeout: 10_000 });

  // Practice is separate from the stream and shared with Cameras.
  await expect(page.locator("#mode")).toHaveText("OBS control");
  await page.locator("#mode").click();
  await expect(page.locator("#mode")).toHaveText("Practice");
  await expect(page.locator("#stb-stream")).toHaveText("ON AIR");
  await page.locator("#showtime-bar nav a", { hasText: "Cameras" }).click();
  await expect(page).toHaveURL(/panel\.html#/);
  await expect(page.locator("#mode")).toHaveText("Practice", { timeout: 10_000 });
  await page.locator("#mode").click();
  await expect(page.locator("#mode")).toHaveText("OBS control");

  // Next service item, two presses: the top bar on every station moves on.
  await page.locator("#next").click();
  await expect(page.locator("#next")).toHaveText("Press again: start with Welcome");
  await page.locator("#next").click();
  await expect(page.locator("#stb-now")).toContainText("Welcome", { timeout: 10_000 });
  await expect(page.locator("#stb-where")).toHaveText("Now · 1 of 3");
  await page.locator("#next").dblclick();
  await expect(page.locator("#stb-now")).toContainText("Worship set", { timeout: 10_000 });

  // Presenter opens the item that goes with it, and nothing goes on the screens.
  await page.locator("#showtime-bar nav a", { hasText: "Presenter" }).click();
  await expect(page.locator('#service li.chosen')).toContainText("Worship set", { timeout: 10_000 });
  await expect(page.locator('#service li.chosen')).toContainText("Now in the service");
  await expect(page.locator("#service .liveLabel")).toHaveCount(0);
  await page.screenshot({ path: `${PROOF}/presenter-follows-1440.png` });

  // Space on the bar's Safe scene button presses that button and does not take a slide.
  await page.locator("#stb-safe").focus();
  const safe = page.waitForRequest((r) => r.url().endsWith("/api/safe") && r.method() === "POST", { timeout: 10_000 });
  await page.keyboard.press(" ");
  await safe;
  await expect(page.locator("#service .liveLabel")).toHaveCount(0);

  // With Welcome still on screen, Presenter opened again starts on the item the service is on.
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await page.keyboard.press(" ");
  await expect(page.locator("#service li", { hasText: "Welcome" }).locator(".liveLabel")).toHaveCount(1, { timeout: 10_000 });
  await page.reload();
  await expect(page.locator('#service li.chosen')).toContainText("Worship set", { timeout: 10_000 });
  await page.waitForTimeout(2500);
  await expect(page.locator('#service li.chosen')).toContainText("Worship set");

  // A service move made while a dialog is open waits, and is applied when the dialog closes.
  const rundown = (command: string, itemId: string) => page.request.post(`${base.replace("/obs/pages/", "")}/api/rundown`,
    { headers: { "X-Kit-Token": token, "Content-Type": "application/json" }, data: { command, itemId } });
  await page.locator("#settings").click();
  await expect(page.locator("#settingsdialog")).toBeVisible();
  expect((await rundown("rundown.back", "worship")).status()).toBe(200);
  await expect(page.locator("#stb-now")).toContainText("Welcome", { timeout: 10_000 });
  await expect(page.locator('#service li.chosen')).toContainText("Worship set");
  await page.keyboard.press("Escape");
  await expect(page.locator('#service li.chosen')).toContainText("Welcome", { timeout: 10_000 });
  expect((await rundown("rundown.next", "welcome")).status()).toBe(200);
  await expect(page.locator('#service li.chosen')).toContainText("Worship set", { timeout: 10_000 });

  // The other two stations carry the bar too.
  await page.locator("#showtime-bar nav a", { hasText: "Tracks" }).click();
  await expect(page.locator("h1")).toHaveText("Tracks");
  await expect(page.locator("#stb-now")).toContainText("Worship set", { timeout: 10_000 });
  // Tracks' own "Presenter listens" line keeps to itself and leaves the bar's mode button alone.
  await expect(page.locator("#followmode")).toHaveText("No, following is off");
  await page.waitForTimeout(2500);
  await expect(page.locator("#mode")).toHaveText("OBS control");
  await page.locator("#showtime-bar nav a", { hasText: "Levels" }).click();
  await expect(page.locator('#showtime-bar nav a[aria-current="page"]')).toHaveText("Levels");

  // Next armed for one part is refused if the service moves before the second press.
  await page.locator("#showtime-bar nav a", { hasText: "Cameras" }).click();
  await expect(page.locator("#stb-now")).toContainText("Worship set", { timeout: 10_000 });
  await page.locator("#next").click();
  await expect(page.locator("#next")).toHaveText("Press again: next is Closing");
  expect((await rundown("rundown.back", "worship")).status()).toBe(200);
  await page.waitForTimeout(1300);   // Cameras reads the service every second; the arm lasts four
  await page.locator("#next").click();
  await expect(page.locator("#log li").first()).toContainText("stale");
  await page.waitForTimeout(1500);
  await expect(page.locator("#stb-now")).toContainText("Welcome");

  // At phone width the bar wraps and Status still reads top to bottom.
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(`${base}status.html#${token}`);
  await expect(page.locator("#rows li").first()).toBeVisible({ timeout: 10_000 });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await page.screenshot({ path: `${PROOF}/status-375.png`, fullPage: true });

  const journal = readFileSync(join(folder, "journal.jsonl"), "utf8");
  expect(journal).toContain('"action": "station.change"');
});

test("Status pairs equipment icons with readings and keeps checklist progress in sync at the keyboard", async ({ page }) => {
  const { base, token } = await start();
  await page.setViewportSize({ width: 1100, height: 720 });
  await page.goto(`${base}status.html#${token}`);
  await expect(page.locator("#watched")).toBeVisible({ timeout: 10000 });
  const recording = page.getByLabel("Recording is on");
  await recording.focus();
  await page.screenshot({ path: PROOF + "/status-pending.png" });
  await page.keyboard.press("Space");
  await expect(page.locator("#checks-left")).toHaveText("6 of 7 still to check today.");
  await expect(recording).toBeFocused();
  await expect(recording.locator("..")).toHaveClass(/done/, { timeout: 1500 });
  const completed = page.getByRole("progressbar", { name: "Checks completed" });
  await expect(completed).toHaveJSProperty("value", 1);
  await expect(completed).toHaveJSProperty("max", 7);
  await page.screenshot({ path: PROOF + "/status-complete.png" });
  await page.keyboard.press("Space");
  await expect(completed).toHaveJSProperty("value", 0);
  await expect(recording.locator("..")).not.toHaveClass(/done/);
  await expect(page.locator("#rows li svg")).toHaveCount(await page.locator("#rows li").count());
  await expect(page.getByRole("heading", { name: "Broadcast" })).toBeVisible();
  await expect(page.locator("#rows")).toContainText("StreamingOn air");
  await expect(page.locator("#watched")).toBeInViewport();
  await page.screenshot({ path: PROOF + "/status-laptop.png", fullPage: true });
});

test("Status waits for its first reading before claiming readiness or an OBS failure", async ({ page }) => {
  const { base, token } = await start(true);
  await page.setViewportSize({ width: 1100, height: 720 });
  await page.goto(`${base}status.html#${token}`);
  await expect(page.getByLabel("Recording is on")).toBeVisible();
  await expect(page.locator("#checked")).toContainText("Waiting");
  await page.screenshot({ path: PROOF + "/status-initial.png", fullPage: true });
  await expect(page.locator("#clear")).toBeHidden({ timeout: 1000 });
  await expect(page.locator("#rows")).not.toContainText("Not answering");
  writeFileSync(join(folder, "health-ready"), "");
  await expect(page.locator("#rows")).toContainText("OBSConnected", { timeout: 10000 });
  await page.locator("#watched").click();
  await expect(page.locator("#clear")).toBeVisible();
});
