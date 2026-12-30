/**
 * The Service Panel spike (obs/pages/panel.html), served by tools/spine.py with a stand-in OBS
 * (tools/fake_obs.py --pictures) that gives every scene and camera a picture. It never touches a
 * real OBS, audio device or microphone.
 *
 * What it proves:
 * - Program, Preview, every scene and every camera show a picture from OBS.
 * - The sample service, typed into the transcript, brings suggested takes.
 * - In Practice a take is only written in the log, and OBS is sent nothing.
 * - With OBS control, a click on a camera cuts to it, and a click on a scene puts it on Preview.
 * - Next part takes two presses: the first press says what the second will do.
 *
 * Screenshots land in test-results/proof/: panel-1440 and panel-1440-suggestions.
 */
import { expect, test } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { createServer, type Server } from "node:http";
import { mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-panel-e2e";
const children: ChildProcess[] = [];
let folder = "";
let modelServer: Server | null = null;
const asked: string[] = [];

// A stand-in for the local model: it always picks the next part, and keeps what it was told.
function startModel(): Promise<number> {
  return new Promise((done) => {
    modelServer = createServer((req, res) => {
      let body = "";
      req.on("data", (c) => (body += c));
      req.on("end", () => {
        asked.push(body);
        res.setHeader("Content-Type", "application/json");
        res.end(JSON.stringify({ choices: [{ message: { content: '{"take": "next", "confidence": 0.7, "why": "the welcome is wrapping up"}' } }] }));
      });
    }).listen(0, "127.0.0.1", () => done((modelServer!.address() as { port: number }).port));
  });
}

function said(child: ChildProcess, pattern: RegExp): Promise<RegExpMatchArray> {
  return new Promise((done, fail) => {
    let output = "";
    const timer = setTimeout(() => fail(new Error("no start line in: " + output)), 20_000);
    const read = (chunk: Buffer) => { output += chunk.toString(); const m = output.match(pattern); if (m) { clearTimeout(timer); done(m); } };
    child.stdout!.on("data", read);
    child.stderr!.on("data", read);
  });
}

async function start(studio = true) {
  folder = mkdtempSync(join(tmpdir(), "kit-panel-"));
  mkdirSync(join(folder, "media"));
  const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD, ...(studio ? ["--studio"] : []), "--pictures", "--cameras", "Worship cams=Wide,Keys,Desk", "--cameras", "Worship=Worship cams", "--exit-with-stdin"], { cwd: ROOT });
  children.push(obs);
  const port = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
  writeFileSync(join(folder, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port, password: PASSWORD })};\n`);
  writeFileSync(join(folder, "mixer.json"), JSON.stringify({
    mixer: { device: "Test mixer" }, cameraScene: "Worship cams",
    follow: { thresholdDb: -40, settleSeconds: 0.1, recentSeconds: 30, holdSeconds: 0.3, rest: "Wide", auto: false },
    cameras: { Wide: "the whole room", Keys: "close on the keys", Desk: "the desk and the guitar" },
    channels: [{ usb: 1, name: "Vocal", where: "centre", camera: "Wide" }],
    model: { address: `http://127.0.0.1:${await startModel()}`, name: "fake-model", use: false, timeoutSeconds: 2 },
  }));
  const show = JSON.parse(readFileSync(join(ROOT, "obs/show.example.json"), "utf8"));
  show.profile.title = "Sunday, 10 AM";
  delete show.timing;
  show.keys = []; show.scenes = [];
  show.plan = [
    { itemId: "welcome", title: "Welcome", kind: "talk", durationSeconds: 180, scene: "Host" },
    { itemId: "worship", title: "Worship set", kind: "worship", durationSeconds: 1200, scene: "Worship" },
    { itemId: "prayer", title: "Prayer", kind: "prayer", durationSeconds: 180, scene: "Host" },
    { itemId: "sermon", title: "Sermon", kind: "talk", durationSeconds: 1800, scene: "Host" },
    { itemId: "closing", title: "Closing", kind: "talk", durationSeconds: 120, scene: "Closing" },
  ];
  writeFileSync(join(folder, "media/show.json"), JSON.stringify(show));
  writeFileSync(join(folder, "feed.tmp"), JSON.stringify({ levels: [-120] }));
  renameSync(join(folder, "feed.tmp"), join(folder, "feed.json"));
  const spine = spawn("python3", ["tools/spine.py", "--port", "0", "--connection-file", join(folder, "connection.js"), "--token-file", join(folder, "media/remote.json"),
    "--show-file", join(folder, "media/show.json"), "--run-file", join(folder, "run.json"),
    "--mixer-file", join(folder, "mixer.json"), "--feed-file", join(folder, "feed.json"), "--journal-file", join(folder, "journal.jsonl"), "--exit-with-stdin"], { cwd: ROOT });
  children.push(spine);
  const m = await said(spine, /(http:\/\/127\.0\.0\.1:\d+)\/obs\/pages\/stage\.html#(\S+)/);
  return `${m[1]}/obs/pages/panel.html#${m[2]}`;
}

test.afterEach(async () => {
  for (const child of children.splice(0)) child.kill();
  modelServer?.close(); modelServer = null;
  if (folder) rmSync(folder, { recursive: true, force: true });
});

test("scene clicks control OBS immediately and Practice logs without switching the stream", async ({ page }) => {
  const address = await start();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(address);
  await expect(page.locator("#scenes .thumb img").first()).toBeVisible({ timeout: 10_000 });
  await expect(page.locator("#cameras .thumb img")).toHaveCount(3, { timeout: 10_000 });
  const mode = page.locator("#mode");
  const preview = page.locator("#pv .name");
  const closing = page.locator("#scenes .thumb", { hasText: "Closing" });
  const program = await page.locator("#pg .name").innerText();
  await closing.click();
  await page.screenshot({ path: PROOF + "/scene-click.png" });
  await expect(preview).toHaveText("Closing");
  await expect(page.locator("#pg .name")).toHaveText(program);
  await expect(mode).toHaveText("OBS control");
  await expect(page.locator("#scenenote")).toContainText("Preview");
  await expect(page.locator("#stb-stream")).toHaveText("NOT STREAMING");
  await page.screenshot({ path: PROOF + "/scene-preview.png" });
  await mode.click();
  await expect(mode).toHaveText("Practice");
  await expect(page.locator("#scenenote")).toContainText("log only");
  await expect(page.locator("#camnote")).toContainText("log only");
  await page.locator("#scenes .thumb", { hasText: "Host" }).click();
  await expect(page.locator("#log")).toContainText("Practice · Scene: Host");
  await expect(preview).toHaveText("Closing");
  await page.screenshot({ path: PROOF + "/scene-practice.png" });
  await page.locator("#next").click();
  await expect(page.locator("#next")).toHaveText("Press again: start with Welcome");
  await mode.click();
  await expect(mode).toHaveText("OBS control");
  // A practice confirmation cannot turn into a real take.
  await expect(page.locator("#next")).not.toHaveAttribute("data-armed", "true", { timeout: 1000 });
  await page.locator("#scenes .thumb", { hasText: "Host" }).click();
  await expect(preview).toHaveText("Host");
  await expect(page.locator("#stb-stream")).toHaveText("NOT STREAMING");
  await page.screenshot({ path: PROOF + "/scene-control.png" });
});

test("a Preview click cannot become a Program cut if Studio Mode changes", async ({ page }) => {
  await page.goto(await start(false));
  await expect(page.locator("#scenenote")).toContainText("Program");
  const original = await page.locator("#pg .name").innerText();
  // Simulate a stale display while OBS itself is out of Studio Mode.
  await page.route("**/api/scene", route => {
    const body = route.request().postDataJSON();
    if (body.expectedStudio === false) body.expectedStudio = true;
    return route.continue({ postData: JSON.stringify(body) });
  });
  const reply = page.waitForResponse("**/api/scene");
  await page.locator("#scenes .thumb", { hasText: "Closing" }).click();
  expect((await reply).status()).toBe(409);
  await expect(page.locator("#log")).toContainText("Studio Mode changed");
  await expect(page.locator("#pg .name")).toHaveText(original);
});

test("holding Space on Preview across a mode change cancels the gesture", async ({ page }) => {
  let studio = true;
  let clicks = 0;
  await page.route("**/api/rundown", async route => {
    const response = await route.fetch();
    const json = await response.json();
    json.obs.studio = studio;
    await route.fulfill({ response, json });
  });
  page.on("request", request => { if (request.url().endsWith("/api/scene")) clicks++; });
  await page.goto(await start(false));
  await expect(page.locator("#scenenote")).toContainText("click for Preview");
  await page.locator("#scenes .thumb", { hasText: "Closing" }).focus();
  await page.keyboard.down("Space");
  studio = false;
  await expect(page.locator("#scenenote")).toContainText("directly to Program");
  await page.keyboard.up("Space");
  await page.waitForResponse("**/api/rundown");
  expect(clicks).toBe(0);
});

test("without Studio Mode a scene goes directly to Program", async ({ page }) => {
  await page.goto(await start(false));
  await expect(page.locator("#scenenote")).toContainText("Program");
  await page.locator("#scenes .thumb", { hasText: "Closing" }).click();
  await expect(page.locator("#pg .name")).toHaveText("Closing");
  await expect(page.locator("#take")).toBeDisabled();
});

test("sample transcript cannot execute a spoken command", async ({ page }) => {
  const address = await start();
  const [target, token] = address.split("#");
  await page.request.post(new URL("/api/station", target).href, {
    headers: { "X-Kit-Token": token }, data: { command: "mode", mode: "live" },
  });
  const takes: string[] = [];
  page.on("request", request => {
    if (request.method() === "POST" && request.url().endsWith("/api/camera")) takes.push(request.url());
  });
  await page.goto(address);
  await expect(page.locator("#cameras .thumb")).toHaveCount(3);
  await page.evaluate(() => { (window as any).Takes.SAMPLE = ["showtime camera Keys"]; });
  await page.locator("#sample").click();
  await expect(page.locator("#sample")).toHaveText("Play a sample service");
  expect(takes).toEqual([]);
});

test("the panel shows real pictures, suggests takes from the transcript, and takes them", async ({ page }) => {
  const address = await start();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(address);
  await expect(page.locator("#pg img")).toBeVisible({ timeout: 10_000 });
  await expect(page.locator("#pv img")).toBeVisible();
  await expect(page.locator("#scenes .thumb img").first()).toBeVisible({ timeout: 10_000 });
  await expect(page.locator("#cameras .thumb")).toHaveCount(3, { timeout: 10_000 });
  await expect(page.locator("#cameras .thumb img")).toHaveCount(3, { timeout: 10_000 });
  await expect(page.locator("#mode")).toHaveText("OBS control");
  await page.locator("#mode").click();
  await expect(page.locator("#mode")).toHaveText("Practice");
  await page.locator("#next").click();
  await expect(page.locator("#next")).toHaveText("Press again: start with Welcome");
  await page.locator("#next").click();   // rehearsal: written in the log only
  await expect(page.locator("#log")).toContainText("Practice · Next part · log only");
  await expect(page.locator("#now")).toHaveText("Not started");
  await page.screenshot({ path: `${PROOF}/panel-1440.png` });

  // OBS control: start the run, so there is a now and a next, then play the sample.
  await page.locator("#mode").click();
  await expect(page.locator("#mode")).toHaveText("OBS control");
  await page.locator("#next").dblclick();
  await expect(page.locator("#now")).toHaveText("Welcome", { timeout: 5_000 });
  await page.locator("#sample").click();
  await expect(page.locator("#suggestions li").first()).toBeVisible({ timeout: 20_000 });
  await expect(page.locator("#suggestions")).toContainText("Next: Worship set", { timeout: 20_000 });
  await page.screenshot({ path: `${PROOF}/panel-1440-suggestions.png` });
  await expect(page.locator("#decider")).toContainText("fake-model", { timeout: 10_000 });
  await expect(page.locator("#suggestions .src").first()).toHaveText("MODEL");
  expect(asked.join("")).toContain("lastWordsSpoken");
  await page.locator("#suggestions li", { hasText: "Next: Worship set" }).first().locator(".go").click();
  await expect(page.locator("#now")).toHaveText("Worship set", { timeout: 5_000 });

  await page.locator("#cameras .thumb", { hasText: "Keys" }).click();
  await expect(page.locator("#log")).toContainText("Took Camera: Keys");
  await page.locator("#scenes .thumb", { hasText: "Closing" }).click();
  await expect(page.locator("#log")).toContainText("Took Scene: Closing");
  await expect(page.locator("#pv .name")).toHaveText("Closing", { timeout: 5_000 });
  // Call names: Desk becomes Guitar, and the thumbnail says so with its OBS name beside it.
  await page.locator("#names-open").click();
  await expect(page.locator("#names-rows tr")).not.toHaveCount(0);
  const desk = page.locator("#names-rows tr", { hasText: "Desk" });
  await desk.locator(".c").fill("Guitar");
  await desk.locator(".s").fill("acoustic, the desk");
  await page.locator("#names-save").click();
  await expect(page.locator("#names-saved")).toHaveText("Saved.");
  await page.screenshot({ path: `${PROOF}/panel-1440-names.png` });
  await page.locator("#names-close").click();
  await expect(page.locator("#cameras .thumb .name")).toContainText(["Guitar"]);
  expect(JSON.parse(readFileSync(join(folder, "media/calls.json"), "utf8")).calls.Desk).toEqual({ call: "Guitar", say: ["acoustic", "the desk"] });
  const journal = readFileSync(join(folder, "journal.jsonl"), "utf8");
  expect(journal).toContain('"action": "camera.take"');
  expect(journal).toContain('"source": "panel"');

  // Next on the last part ends the run, so the service can be finished from the panel.
  for (const title of ["Prayer", "Sermon", "Closing"]) {
    await page.locator("#next").dblclick();
    await expect(page.locator("#now")).toHaveText(title, { timeout: 5_000 });
  }
  await expect(page.locator("#next")).toHaveText("End the service ▸");
  await expect(page.locator("#next")).toBeEnabled();
  await page.locator("#next").click();
  await expect(page.locator("#next")).toHaveText("Press again: end the service");
  await page.locator("#next").click();
  await expect(page.locator("#now")).toHaveText("The run is over", { timeout: 5_000 });
});

test("returning to OBS control cancels held Practice camera and Take buttons", async ({ page }) => {
  await page.goto(await start());
  const sent: string[] = [];
  page.on("request", request => {
    if (request.method() === "POST" && /\/api\/(camera|press)$/.test(request.url())) sent.push(request.url());
  });
  for (const selector of ["#take", "#cameras .thumb"]) {
    await page.locator("#mode").click();
    await expect(page.locator("#take")).toHaveText("Log take");
    await page.locator(selector).first().focus();
    await page.keyboard.down("Space");
    await page.locator("#mode").evaluate((button: HTMLButtonElement) => button.click());
    await expect(page.locator("#take")).toHaveText("TAKE");
    await page.keyboard.up("Space");
    await page.waitForResponse("**/api/rundown");
  }
  expect(sent).toEqual([]);
});

test("holding Enter cannot confirm Next or trigger another action", async ({ page }) => {
  await page.goto(await start());
  await expect(page.locator("#mode")).toHaveText("OBS control");
  await page.locator("#next").focus();
  await page.keyboard.down("Enter");
  await expect(page.locator("#next")).toHaveAttribute("data-armed", "true");
  await page.keyboard.down("Enter");
  await page.keyboard.up("Enter");
  await expect(page.locator("#next")).toHaveAttribute("data-armed", "true", { timeout: 500 });
  await expect(page.locator("#now")).toHaveText("Not started");
});

test("a held suggestion cannot turn into a Program cut", async ({ page }) => {
  let studio = true;
  await page.route("**/api/rundown", async route => {
    const response = await route.fetch();
    const json = await response.json();
    json.obs.studio = studio;
    await route.fulfill({ response, json });
  });
  await page.goto(await start(false));
  await expect(page.locator("#scenenote")).toContainText("click for Preview");
  await page.evaluate(() => {
    (window as any).Takes.timing = () => [
      { key: "scene:Closing", action: "scene", target: "Closing", label: "Closing", weight: 1 },
    ];
  });
  const go = page.locator("#suggestions .go").first();
  await go.waitFor({ timeout: 10000 });
  await go.focus();
  await page.keyboard.down("Space");
  studio = false;
  await expect(page.locator("#scenenote")).toContainText("directly to Program");
  await page.keyboard.up("Space");
  await page.waitForResponse("**/api/rundown");
  await expect(page.locator("#pg .name")).not.toHaveText("Closing", { timeout: 1000 });
});

test("another station entering Practice cancels a pending mode press", async ({ page }) => {
  const address = await start();
  await page.goto(address);
  const mode = page.locator("#mode");
  await expect(mode).toHaveText("OBS control");
  // Presenter advances on Space outside the shared station bar.
  await page.evaluate(() => document.addEventListener("keydown", event => {
    if (event.key === " " && !(event.target as Element).closest(".stb")) document.body.dataset.advanced = "true";
  }));
  await mode.focus();
  await page.keyboard.down("Space");
  const [url, token] = address.split("#");
  await page.request.post(new URL("/api/station", url).href, {
    headers: { "X-Kit-Token": token }, data: { command: "mode", mode: "rehearsal" },
  });
  await expect(mode).toHaveText("Practice");
  await page.keyboard.down("Space");
  await page.keyboard.up("Space");
  await expect(page.locator("body")).not.toHaveAttribute("data-advanced", "true", { timeout: 500 });
  await page.waitForResponse(r => r.url().endsWith("/api/station") && r.request().method() === "GET");
  await expect(mode).toHaveText("Practice", { timeout: 1000 });
  await mode.click();
  await expect(mode).toHaveText("OBS control");
});

test("Enter held before focusing the shared mode button cannot change mode", async ({ page }) => {
  const url = new URL(await start());
  url.pathname = "/obs/pages/presenter.html";
  await page.goto(url.href);
  const mode = page.locator("#mode");
  await expect(mode).toHaveText("OBS control");
  await page.keyboard.down("Enter");
  await mode.focus();
  await page.keyboard.down("Enter");
  await page.keyboard.up("Enter");
  await page.waitForResponse(r => r.url().endsWith("/api/station") && r.request().method() === "GET");
  await expect(mode).toHaveText("OBS control", { timeout: 800 });
});
