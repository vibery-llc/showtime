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

async function start(studio = true, localInput = false) {
  folder = mkdtempSync(join(tmpdir(), "kit-panel-"));
  mkdirSync(join(folder, "media"));
  const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD, ...(studio ? ["--studio"] : []), "--pictures", "--cameras", "Worship cams=Wide,Keys,Desk", "--cameras", "Worship=Worship cams", "--exit-with-stdin"], { cwd: ROOT });
  children.push(obs);
  const port = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
  writeFileSync(join(folder, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port, password: PASSWORD })};\n`);
  writeFileSync(join(folder, "mixer.json"), JSON.stringify({
    mixer: { device: localInput ? "" : "Test mixer" }, cameraScene: "Worship cams",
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
  // Only the local test executable can capture. Emit a continuous synthetic stereo WAV.
  if (localInput) writeFileSync(join(folder, "ffmpeg"), `#!/usr/bin/env python3
import sys, time, wave
if "-list_devices" in sys.argv:
    print("[AVFoundation indev @ 0x0] AVFoundation audio devices:", file=sys.stderr)
    for i, name in enumerate(["1 USB Pro", "Mic", "1 USB", "Twin", "Twin"]):
        print(f"[AVFoundation indev @ 0x0] [{i}] {name}", file=sys.stderr)
    sys.exit(1)
assert sys.argv[sys.argv.index("-i")+1] == ":2"
out = wave.open(sys.stdout.buffer, "wb")
out.setparams((2, 2, 48000, 4800000, "NONE", "NONE"))
while True:
    out.writeframesraw(bytes(9600))
    time.sleep(.05)
`, { mode: 0o700 });
  const spine = spawn("python3", ["tools/spine.py", "--port", "0", "--connection-file", join(folder, "connection.js"), "--token-file", join(folder, "media/remote.json"),
    "--show-file", join(folder, "media/show.json"), "--run-file", join(folder, "run.json"),
    "--mixer-file", join(folder, "mixer.json"), ...(localInput ? [] : ["--feed-file", join(folder, "feed.json")]), "--journal-file", join(folder, "journal.jsonl"), "--exit-with-stdin"], {
    cwd: ROOT, env: { ...process.env, PATH: folder + ":" + process.env.PATH },
  });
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
  await expect(page.locator("#log")).toContainText("Selected Keys in Worship cams");
  await page.locator("#scenes .thumb", { hasText: "Closing" }).click();
  await expect(page.locator("#log")).toContainText("Preview · Closing");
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

test("spoken camera cues distinguish selection from Program and flag a black source", async ({ page }) => {
  const address = await start();
  const actions: string[] = [];
  let black = false;
  page.on("request", r => {
    if (r.method() === "POST" && /\/api\/(camera|press|scene)$/.test(r.url())) actions.push(r.url().split("/").pop()!);
  });
  await page.route("**/api/health", async route => {
    const response = await route.fetch();
    const json = await response.json();
    const keys = json.follow?.cameras.find((c: { name: string }) => c.name === "Keys"); if (keys) keys.picture = black ? "black" : "picture";
    await route.fulfill({ response, json });
  });
  await page.setViewportSize({width: 1440, height: 1100});
  await page.goto(address);
  await expect(page.locator("#cameras .thumb img")).toHaveCount(3);
  const program = await page.locator("#pg .name").innerText();
  const hear = (text: string) => page.evaluate(line => (window as any).showtimeHeard(line, true), text);
  await hear("Show me the keys");
  const cue = page.locator("#suggestions li").filter({hasText: "Camera: Keys"}).first();
  await expect(cue).toBeVisible();
  await page.screenshot({path: PROOF + "/cue.png", fullPage: true});
  await cue.locator(".go").click();
  await expect.poll(() => actions).toEqual(["camera"]);
  await expect(page.locator("#log")).toContainText("Keys");
  await page.screenshot({path: PROOF + "/selected.png", fullPage: true});
  await expect(page.locator("#log")).toContainText("Selected Keys in Worship cams");
  await expect(page.locator("#pg .name")).toHaveText(program);
  await page.locator("#previewCameras").click();
  await expect(page.locator("#pv .name")).toHaveText("Worship cams");
  await expect(page.locator("#pg .name")).toHaveText(program);
  await page.screenshot({path: PROOF + "/preview.png", fullPage: true});
  await page.locator("#cameras .thumb", {hasText:"Desk"}).click();
  black = true;
  await expect(page.locator("#cameras .thumb", {hasText:"Keys"})).toContainText("BLACK");
  await hear("Show me the keys");
  await expect(cue.locator(".go")).toBeDisabled();
  await expect(cue).toContainText("No picture");
  await page.evaluate(() => (document.activeElement as HTMLElement).blur());
  await page.keyboard.press("Enter");
  await page.screenshot({path: PROOF + "/black.png", fullPage: true});
  await expect(page.locator("#log")).toContainText("No picture");
  expect(actions).toEqual(["camera", "scene", "camera"]);
});

test("plain spoken scene requests offer Preview without executing partial speech", async ({ page }) => {
  await page.goto(await start());
  await expect(page.locator("#scenes .thumb img").first()).toBeVisible();
  await page.evaluate(() => (window as any).showtimeHeard("Go to Closing", false));
  await expect(page.locator("#transcript .interim")).toContainText("Closing");
  await expect(page.locator("#pv .name")).toHaveText("Host");
  await page.evaluate(() => (window as any).showtimeHeard("Go to Closing.", true));
  const go = page.locator("#suggestions .go").first();
  await expect(go).toContainText("Preview");
  await go.click();
  await expect(page.locator("#pv .name")).toHaveText("Closing");
  await expect(page.locator("#log")).toContainText("Preview · Closing");
});

test("the Mac mixer choice starts and stops metering without restarting OBS or the service", async ({ page }) => {
  test.skip(process.platform !== "darwin", "AVFoundation input");
  const address = await start(true, true);
  const [url, token] = address.split("#");
  const capture = async () => (await (await page.request.get(new URL("/api/mixer", url).href,
    { headers: { "X-Kit-Token": token } })).json()).capture;
  await page.goto(address);
  await expect.poll(async () => (await capture()).state).toBe("no-device");
  await expect(page.locator("#health")).toContainText("Mixer input", { timeout: 8000 });
  const select = (device: string) => writeFileSync(join(folder, "media/mixer-input.json"), JSON.stringify({device}));
  select("1 USB");
  await expect.poll(capture, { timeout: 10000 }).toEqual({device: "1 USB", count: 2, state: "listening"});
  select("Twin");
  await expect.poll(capture, { timeout: 10000 }).toEqual({device: "Twin", count: 0, state: "no-mixer"});
  select("");
  await expect.poll(capture, { timeout: 10000 }).toEqual({device: "", count: 0, state: "no-device"});
});

test("production profiles isolate the home rehearsal from the service and venue cues", async ({ page, context }) => {
  const address = await start();
  const settings = await context.newPage();
  await page.goto(address);
  await settings.goto(address.replace("panel.html", "status.html"));
  const profile = settings.getByRole("combobox", { name: "Production profile" });
  const rehearsal = page.getByRole("region", { name: "Sharing rehearsal" });
  const button = (name: string) => rehearsal.getByRole("button", { name, exact: true });
  await expect(profile).toHaveValue("worship");
  await expect(rehearsal).toHaveCount(0);
  await expect(page.locator("#pg .name")).not.toBeEmpty();
  const program = await page.locator("#pg .name").innerText();
  const writes: string[] = [];
  context.on("request", r => { if (r.method() === "POST") writes.push(r.url()); });
  await profile.selectOption("venue");
  await expect(page.getByRole("heading", { name: "Cue list" })).toBeVisible();
  await expect(page.locator("#stb-where")).toContainText("Cue list");
  await expect(rehearsal).toHaveCount(0);
  await expect(page.getByText("Planned · 3:00")).toBeVisible();
  await profile.selectOption("home");
  await settings.reload();
  await expect(profile).toHaveValue("home");
  await expect(page.getByRole("link", { name: "Tracks" })).toHaveCount(0);
  await expect(button("Camera")).toHaveAttribute("aria-pressed", "true");
  await expect(button("Hold")).toBeDisabled();
  await button("Follow me").press("Enter");
  await expect(rehearsal).toContainText("Studio review");
  await button("Hold").click();
  await expect(rehearsal).toContainText("Studio review");
  await button("Follow me").click();
  await button("Next sample").click();
  await button("Keep private").click();
  await button("Next sample").click();
  await expect(button("Include in replay")).toHaveCount(0);
  await expect(rehearsal).toContainText("Studio review");
  await button("Next sample").click();
  await expect(rehearsal).toContainText("Blank");
  await button("Camera").click();
  await button("Follow me").click();
  await button("Next sample").click();
  await button("Include in replay").click();
  await button("Next sample").click();
  await expect(rehearsal).toContainText("Archive update");
  await button("Next sample").click();
  await expect(rehearsal).toContainText("Blank");
  await settings.evaluate(() => {
    const picker = document.querySelector<HTMLSelectElement>("#production-profile")!;
    for (const value of ["worship", "home"]) {
      picker.value = value;
      picker.dispatchEvent(new Event("change"));
    }
  });
  await expect(button("Camera")).toHaveAttribute("aria-pressed", "true");
  await profile.selectOption("worship");
  await expect(page.getByRole("link", { name: "Tracks" })).toBeVisible();
  await expect(rehearsal).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Run sheet" })).toBeVisible();
  await profile.selectOption("home");
  await expect(button("Camera")).toHaveAttribute("aria-pressed", "true");
  await button("Follow me").click();
  await button("Next sample").click();
  await expect(button("Include in replay")).toBeVisible();
  await page.locator("a[data-station=status]").click();
  await profile.selectOption("venue");
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Cue list" })).toBeVisible();
  await expect(rehearsal).toHaveCount(0);
  await expect(page.locator("#pg .name")).toHaveText(program);
  expect(writes).toEqual([]);
});

test("home hides the Tracks link without stranding an open Tracks station", async ({ page, context }) => {
  const address = await start();
  await page.goto(address.replace("panel.html", "tracks.html"));
  const settings = await context.newPage();
  await settings.goto(address.replace("panel.html", "status.html"));
  await settings.getByRole("combobox", { name: "Production profile" }).selectOption("home");
  await expect(settings.getByRole("link", { name: "Tracks" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Tracks" })).toHaveAttribute("aria-current", "page");
});

test("Enter stays in sharing rehearsal and station navigation with a pending scene", async ({ page, context }) => {
  const address = await start(false);
  await page.goto(address.replace("panel.html", "status.html"));
  await page.getByRole("combobox", { name: "Production profile" }).selectOption("home");
  await page.goto(address);
  await expect(page.locator("#scenenote")).toContainText("Program");
  const writes: string[] = [];
  page.on("request", r => { if (r.method() === "POST" && /\/api\/(scene|camera|press|take|rundown)$/.test(r.url())) writes.push(r.url()); });
  await page.evaluate(() => {
    (window as any).showtimeHeard("Go to Closing.", true);
    // Like macOS WebKit, deliver the click without focusing the button on mouse down.
    document.querySelector(".sharing")!.addEventListener("mousedown", e => e.preventDefault());
  });
  const offer = page.locator("#suggestions .go").first();
  await expect(offer).toBeVisible();
  for (const label of ["Follow me", "Hold", "Follow me", "Next sample", "Camera"]) {
    const button = page.locator(".sharing").getByRole("button", { name: label, exact: true });
    await button.click();
    await page.keyboard.press("Enter");
    await expect(offer).toBeVisible({ timeout: 1000 });
    expect(writes).toEqual([]);
  }
  // The focused answer can disappear when another station changes profile.
  const settings = await context.newPage();
  await settings.goto(address.replace("panel.html", "status.html"));
  await page.bringToFront();
  await page.locator(".sharing [data-mode=follow]").click();
  await page.locator(".sharing .advance").click();
  await expect(page.locator(".sharing [data-choice=no]")).toBeFocused();
  const profile = settings.getByRole("combobox", { name: "Production profile" });
  await profile.selectOption("worship");
  await expect(page.locator(".sharing")).toHaveCount(0);
  await profile.selectOption("home");
  const hold = page.locator(".sharing [data-mode=hold]");
  await expect(hold).toBeDisabled();
  await page.keyboard.press("Enter");
  await expect(offer).toBeVisible({ timeout: 1000 });
  const bounds = (await hold.boundingBox())!;
  await page.mouse.click(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
  await page.keyboard.press("Enter");
  await expect(offer).toBeVisible({ timeout: 1000 });
  expect(writes).toEqual([]);
  // Switching to Home can also hide a focused Tracks link.
  await profile.selectOption("venue");
  const tracks = page.locator("a[data-station=tracks]");
  await tracks.focus();
  await expect(tracks).toBeFocused();
  await profile.selectOption("home");
  await expect(tracks).toBeHidden();
  await page.keyboard.press("Enter");
  await expect(offer).toBeVisible({ timeout: 1000 });
  await page.locator("a[data-station=status]").press("Enter");
  await expect(page).toHaveURL(/status\.html/, { timeout: 2000 });
  expect(writes).toEqual([]);
});
