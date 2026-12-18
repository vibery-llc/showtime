/**
 * The Keys tab of the Stage app (obs/pages/stage.html, drawn by obs/pages/keys.js), served by
 * tools/remote.py the way a phone gets it, with a stand-in OBS (tools/fake_obs.py) behind it. It
 * never touches a real OBS. These are the phone remote's checks: its keys are that tab now, and
 * every test here opens the phone remote's old address (obs/pages/remote.html), as a phone that
 * was paired before this change does.
 *
 * What it proves:
 * - The old address opens the app on its Keys tab, paired, with the token carried over and taken
 *   out of the address bar.
 * - The tab has the Stream Deck's keys (stream-deck/keys.json) plus Screen Share, laid out in the
 *   pages of stream-deck/pages.json with a bar that jumps to each, at a size a thumb can hit on a
 *   375-wide phone, and it has no stream or record key. It says a Stream Deck has the same keys.
 * - It shows what OBS is doing: the key of the scene on air is filled red, the Preview scene is
 *   outlined, an overlay that is switched on says "On", a muted mic is marked, and Take is there
 *   only in Studio Mode. Nothing else on the tab is red, and it is drawn in the app's own colours.
 * - Pressing a key changes OBS and the page follows.
 * - Without the pairing token the app shows "Pair this device" and no keys.
 * - With OBS closed the tab says "Not connected to OBS" and its keys are off.
 * - The mic key names the OBS input it mutes.
 * - The tab is drawn from the run the app asks for once a second, whose answer says what OBS is
 *   doing. While one request for the run is waiting, the app starts no other, and it gives the
 *   waiting one up after about four seconds. A key still works meanwhile.
 * - When OBS answers but cannot say what it is showing, the tab says that and not "Open OBS".
 * - A key press that gets no answer is given up after about six seconds. The tab says the key may
 *   or may not have been applied, takes the next press, and goes back to asking for the run.
 * - Opening the pairing address in a tab that already has the app open pairs it, whether the tab
 *   was unpaired or held a token that has since been replaced.
 * - The deadlines hold when an answer's headers arrive and its body never does, and in a browser
 *   that cannot cancel a request. Pairing again while requests are waiting leaves one request
 *   for the run open at a time and one key press at a time.
 * - The page loads only from the remote, and nothing it is sent holds the OBS password.
 *
 * Screenshots land in test-results/proof/ (gitignored) as a side effect: phone (375) and desktop (1440).
 */
import { expect, test, type Page } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { createServer, request as httpRequest, type Server } from "node:http";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-e2e_9Kd2";
// The Stage app's colours: its live red, and the tokens the other marks are outlined in.
const LIVE = "rgb(213, 53, 59)";
const RAISED = "rgb(31, 45, 63)";
const INK = "rgb(246, 239, 224)";
const OK = "rgb(108, 182, 245)";
const WARN = "rgb(245, 184, 61)";
const APP = "/obs/pages/stage.html?tab=keys";
const PHONE = { width: 375, height: 812 };
const DESKTOP = { width: 1440, height: 900 };

/** address: the phone remote's old address with the pairing token, as a phone paired before the Keys tab has it. */
type Kit = { origin: string; address: string; token: string; obs: ChildProcess; remote: ChildProcess; stop: () => void; newToken: () => Promise<string> };
const running: Kit[] = [];
// A run that is cut short still stops the programs it started.
process.on("exit", () => running.forEach((kit) => kit.stop()));

/** Waits for a line of the program's output that matches. */
function said(child: ChildProcess, pattern: RegExp): Promise<RegExpMatchArray> {
  return new Promise((done, fail) => {
    let output = "";
    const timer = setTimeout(() => fail(new Error("no start line in: " + output)), 20_000);
    const read = (chunk: Buffer) => {
      output += chunk.toString();
      const match = output.match(pattern);
      if (match) {
        clearTimeout(timer);
        done(match);
      }
    };
    child.stdout!.on("data", read);
    child.stderr!.on("data", read);
    child.on("exit", () => fail(new Error("stopped early: " + output)));
  });
}

/** A stand-in OBS and a remote pointed at it, each on a free port, with their own temporary files. */
async function startKit(options: { studio?: boolean } = {}): Promise<Kit> {
  const folder = mkdtempSync(join(tmpdir(), "kit-remote-"));
  const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD, ...(options.studio ? ["--studio"] : [])], { cwd: ROOT });
  const obsPort = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
  expect(obsPort, "never the real OBS port").not.toBe(4455);
  writeFileSync(join(folder, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port: obsPort, password: PASSWORD })};\n`);
  // The remote prints the app's address. The old one is the same address with the old page's name.
  const ADDRESS = /(http:\/\/127\.0\.0\.1:(\d+))\/obs\/pages\/stage\.html#(\S+)/;
  const old = (printed: RegExpMatchArray) => `${printed[1]}/obs/pages/remote.html#${printed[3]}`;
  const files = ["--connection-file", join(folder, "connection.js"), "--token-file", join(folder, "remote.json")];
  const remote = spawn("python3", ["tools/remote.py", "--port", "0", ...files], { cwd: ROOT });
  const match = await said(remote, ADDRESS);
  const kit: Kit = {
    origin: match[1], address: old(match), token: match[3], obs, remote,
    stop: () => {
      obs.kill();
      kit.remote.kill();
      rmSync(folder, { recursive: true, force: true });
    },
    // Stops the remote and starts it again on the same port with --new-token. Returns the new pairing address.
    newToken: async () => {
      const stopped = new Promise((done) => kit.remote.once("exit", done));
      kit.remote.kill();
      await stopped;
      kit.remote = spawn("python3", ["tools/remote.py", "--port", match[2], "--new-token", ...files], { cwd: ROOT });
      const again = await said(kit.remote, ADDRESS);
      kit.token = again[3];
      kit.address = old(again);
      return kit.address;
    },
  };
  running.push(kit);
  return kit;
}

const servers: Server[] = [];

test.afterEach(() => {
  while (running.length) running.pop()!.stop();
  while (servers.length) {
    const server = servers.pop()!;
    server.closeAllConnections();
    server.close();
  }
});

/**
 * A plain HTTP server in front of the remote. It passes every request on, except that a call
 * whose path is in `stall` is answered with status 200, headers and the start of a JSON body,
 * and then nothing more. Playwright's route handlers can only send a whole answer, so this is
 * a real server instead.
 */
async function stallingFront(kit: Kit): Promise<{ origin: string; stall: Set<string> }> {
  const stall = new Set<string>();
  const target = new URL(kit.origin);
  const server = createServer((req, res) => {
    if (stall.has(req.url || "")) {
      req.resume();
      res.writeHead(200, { "Content-Type": "application/json", "Cache-Control": "no-store" });
      res.write('{"ok": true, "connected": true, "state": {');
      return;
    }
    const onward = httpRequest({ host: target.hostname, port: target.port, path: req.url, method: req.method, headers: req.headers }, (answer) => {
      res.writeHead(answer.statusCode || 502, answer.headers);
      answer.pipe(res);
    });
    onward.on("error", () => res.destroy());
    req.pipe(onward);
  });
  servers.push(server);
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("the front server has no port");
  return { origin: `http://127.0.0.1:${address.port}`, stall };
}

/** Page errors, every address the page asked for, and every answer's text. */
function watch(page: Page) {
  const seen = { errors: [] as string[], asked: [] as string[], bodies: [] as Promise<string>[] };
  page.on("pageerror", (error) => seen.errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") seen.errors.push(message.text());
  });
  page.on("request", (request) => seen.asked.push(request.url()));
  page.on("response", (response) => seen.bodies.push(response.text().catch(() => "")));
  return seen;
}

const key = (page: Page, target: string) => page.locator(`.key[data-target="${target}"]`);

type Listed = { key: string; title: string; does: string; target?: string };
type Entry = null | { key?: string; scene?: number; input?: number; page?: string };
const PAGES: { id: string; title: string; keys: Entry[] }[] = JSON.parse(readFileSync(join(ROOT, "stream-deck/pages.json"), "utf-8")).pages;
/** The keys the remote serves with no show file: stream-deck/keys.json's, with Screen Share after Gameplay. */
function served(): Listed[] {
  const keys: Listed[] = JSON.parse(readFileSync(join(ROOT, "stream-deck/keys.json"), "utf-8")).keys;
  keys.splice(keys.findIndex((k) => k.target === "Gameplay") + 1, 0, { key: "7", title: "Screen\nShare", does: "scene", target: "Screen Share" });
  return keys;
}
/** The keys each page of stream-deck/pages.json shows for this list, as the phone should draw them. */
function laidOut(keys: Listed[]) {
  const pick = (entry: Entry) =>
    !entry ? undefined
    : entry.key !== undefined ? keys.find((k) => k.key === entry.key)
    : entry.scene !== undefined ? keys.filter((k) => k.does === "scene")[entry.scene]
    : entry.input !== undefined ? keys.filter((k) => k.does === "input")[entry.input]
    : undefined;
  return PAGES.map((p) => ({ id: p.id, title: p.title, keys: p.keys.map(pick).filter((k): k is Listed => !!k) }));
}
/** How many keys the page shows with no show file. A key on two pages is drawn twice. */
const KEYS = laidOut(served()).reduce((sum, p) => sum + p.keys.length, 0);
const take = (page: Page) => page.locator('#page-show .key[data-does="take"]');
const style = (page: Page, selector: string, property: string) =>
  page.locator(selector).evaluate((el, name) => getComputedStyle(el).getPropertyValue(name), property);

test.describe("on a phone", () => {
  test.use({ viewport: PHONE });

  test("the keys are the Stream Deck's, and the page shows and changes what OBS is doing", async ({ page }) => {
    const kit = await startKit({ studio: true });
    const seen = watch(page);
    await page.goto(kit.address);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon. Preview: Host.");
    // The old address has opened the app on its Keys tab. The pairing token is kept by the page and taken out of the address bar.
    await expect(page).toHaveURL(kit.origin + APP);
    await expect(page.getByRole("tab", { name: "Keys" })).toHaveAttribute("aria-selected", "true");
    await expect(page.locator("#pair")).toBeHidden();
    expect(await page.evaluate(() => localStorage.getItem("kit-remote:token"))).toBe(kit.token);
    // The tab is drawn as the rest of the app is: its ground, the device's own type, and no font loaded.
    await page.evaluate(() => document.fonts.ready);
    expect(await page.evaluate(() => [...document.fonts].filter((f) => f.status === "loaded").length)).toBe(0);
    expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgb(15, 22, 32)");
    expect(await style(page, '.key[data-target="Break"]', "font-family")).toBe(await style(page, "#tab-keys", "font-family"));
    await expect(page.locator("#deck")).toHaveText("A Stream Deck with the kit's profile has these keys too: the kit's scenes, overlays, Take and mic mute.");

    // The same keys as stream-deck/keys.json, plus Screen Share after Gameplay, on the pages of
    // stream-deck/pages.json: every key of each page, in its order, and nothing else.
    const pages = laidOut(served());
    expect(pages.map((p) => p.id)).toEqual(["show", "scenes", "sound"]);
    for (const shown of pages) {
      expect(await page.locator(`#page-${shown.id} .key .label`).allTextContents(), shown.title).toEqual(shown.keys.map((k) => k.title));
      await expect(page.locator(`#page-${shown.id}-title`)).toHaveText(shown.title);
    }
    expect(await page.locator("#page-scenes .key[data-does=scene] .label").allTextContents(), "every scene key is on the Scenes page").toEqual(served().filter((k) => k.does === "scene").map((k) => k.title));
    expect(new Set(pages.flatMap((p) => p.keys.map((k) => k.key))), "every key is on some page").toEqual(new Set(served().map((k) => k.key)));
    await expect(page.locator(".key")).toHaveCount(KEYS);
    // The bar at the top names the pages, stays in view, and jumps to each.
    await expect(page.locator("#jump button")).toHaveText(pages.map((p) => p.title));
    await page.locator("#jump button", { hasText: "Sound" }).click();
    await expect(page.locator("#page-sound-title")).toBeInViewport();
    await expect(page.locator("#jump")).toBeInViewport();
    await page.locator("#jump button", { hasText: "Show" }).click();
    await expect(page.locator("#page-show-title")).toBeInViewport();
    // The heading it jumps to takes the focus and lands below the bar, with none of it under the bar,
    // on a tall phone, on a short one, and while the bar holds a note that takes two lines.
    for (const height of [PHONE.height, 600, 601]) {
      await page.setViewportSize({ width: PHONE.width, height });
      if (height === 601) {
        await page.locator("#keys-note").evaluate((note) => { note.textContent = "The computer did not answer. That key may or may not have been applied."; });
        expect(await page.locator("#keys-top").evaluate((bar) => bar.offsetHeight)).toBeGreaterThan(100);
      }
      for (const shown of pages) {
        await page.locator("#jump button", { hasText: shown.title }).click();
        const at = await page.locator(`#page-${shown.id}-title`).evaluate((title) => {
          const r = title.getBoundingClientRect();
          const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          return { top: r.top, bar: document.getElementById("keys-top")!.getBoundingClientRect().bottom, hit: hit && hit.id, focused: document.activeElement === title };
        });
        expect(at.top, `${shown.title} at ${height}: ${JSON.stringify(at)}`).toBeGreaterThanOrEqual(at.bar);
        expect(at.hit, `${shown.title} at ${height}`).toBe(`page-${shown.id}-title`);
        expect(at.focused, `${shown.title} at ${height}`).toBe(true);
      }
    }
    await page.locator("#keys-note").evaluate((note) => { note.textContent = ""; });
    await page.setViewportSize(PHONE);
    await expect(page.locator("#pages")).not.toContainText(/stream|record/i);
    expect((await page.locator("button").allTextContents()).filter((text) => /stream|record|go live/i.test(text))).toEqual([]);

    // Large keys: each is at least 100 wide and 80 tall on a 375-wide phone, and nothing scrolls sideways.
    const sizes = await page.locator(".key").evaluateAll((keys) => keys.map((k) => k.getBoundingClientRect()).map((r) => [Math.round(r.width), Math.round(r.height)]));
    expect(sizes.every(([width, height]) => width >= 100 && height >= 80), JSON.stringify(sizes)).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(PHONE.width);

    // On air is filled red; Preview is outlined and not filled.
    await expect(key(page, "Starting Soon")).toHaveClass(/\blive\b/);
    await expect(key(page, "Starting Soon").locator(".tag")).toHaveText("On air");
    expect(await style(page, '.key[data-target="Starting Soon"]', "background-color")).toBe(LIVE);
    await expect(key(page, "Host")).toHaveClass(/\bpreview\b/);
    await expect(key(page, "Host").locator(".tag")).toHaveText("Preview");
    expect(await style(page, '.key[data-target="Host"]', "border-top-color")).toBe(OK);
    expect(await style(page, '.key[data-target="Host"]', "background-color")).toBe(RAISED);
    await expect(page.locator(".key.live")).toHaveCount(1);
    await expect(page.locator(".key.preview")).toHaveCount(1);

    // Studio Mode: a scene key sets Preview, and Take sends it live.
    await expect(take(page)).toBeVisible();
    await key(page, "Break").click();
    await expect(key(page, "Break")).toHaveClass(/\bpreview\b/);
    await expect(key(page, "Host")).not.toHaveClass(/\bpreview\b/);
    await expect(key(page, "Starting Soon")).toHaveClass(/\blive\b/);
    await take(page).click();
    await expect(key(page, "Break")).toHaveClass(/\blive\b/);
    await expect(key(page, "Break")).toHaveAttribute("aria-current", "true");
    await expect(key(page, "Starting Soon")).not.toHaveClass(/\blive\b/);
    await key(page, "Host").click();
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Break. Preview: Host.");

    // Overlays: a key shows one, the same key hides it, and two can show together.
    const hostName = key(page, "LT: Host"), prompt = key(page, "LT: Prompt");
    await expect(hostName).toHaveAttribute("aria-pressed", "false");
    await hostName.click();
    await expect(hostName).toHaveClass(/\bshowing\b/);
    await expect(hostName).toHaveAttribute("aria-pressed", "true");
    await expect(hostName.locator(".tag")).toHaveText("On");
    expect(await style(page, '.key[data-target="LT: Host"]', "border-top-color")).toBe(INK);
    expect(await style(page, '.key[data-target="LT: Host"]', "background-color")).toBe(RAISED);
    await key(page, "LT: Guest").click();
    await expect(key(page, "LT: Guest")).toHaveClass(/\bshowing\b/);
    await key(page, "LT: Guest").click();
    await expect(key(page, "LT: Guest")).not.toHaveClass(/\bshowing\b/);
    await expect(key(page, "LT: Guest").locator(".tag")).toHaveText("");
    await prompt.click();
    await expect(page.locator(".key.showing")).toHaveCount(2);

    // Mic mute. The key names the OBS input it mutes, so a wrong one is seen before it is pressed.
    const mic = page.locator('.key[data-does="mic"]');
    await expect(mic.locator(".name")).toHaveText("Mic/Aux");
    await expect(mic).toHaveAttribute("aria-pressed", "false");
    await mic.click();
    await expect(mic).toHaveClass(/\bmuted\b/);
    await expect(mic.locator(".tag")).toHaveText("Muted");
    expect(await style(page, '.key[data-does="mic"]', "border-top-color")).toBe(WARN);
    // Red is on the key of the scene on air and nowhere else, and nothing on the tab moves or is see-through.
    const drawn = await page.evaluate(() => {
      const red = (value: string) => {
        const m = /rgba?\((\d+), (\d+), (\d+)/.exec(value);
        return !!m && +m[1] > 180 && +m[2] < 90 && +m[3] < 90;
      };
      const reds: string[] = [], moving: string[] = [];
      document.querySelectorAll<HTMLElement>("body *").forEach((el) => {
        const style = getComputedStyle(el);
        if ([style.color, style.backgroundColor, style.borderTopColor].some(red)) reds.push(el.dataset.target || el.id || el.className || el.tagName);
        if (style.animationName !== "none" || parseFloat(style.transitionDuration) > 0 || style.transform !== "none" || style.opacity !== "1") moving.push(el.id || el.className || el.tagName);
      });
      return { reds, moving };
    });
    expect(drawn.reds, "red is kept for on air").toEqual(["Break"]);
    expect(drawn.moving, "nothing animates, moves or is translucent").toEqual([]);

    // The page keeps following OBS by asking once a second, so the marks hold on a later poll.
    const polled = page.waitForResponse((response) => response.url().endsWith("/api/rundown"));
    await polled;
    await expect(page.locator(".key.showing")).toHaveCount(2);
    await expect(mic).toHaveClass(/\bmuted\b/);
    await page.screenshot({ path: `${PROOF}/remote-phone.png`, fullPage: true });

    // Everything came from the remote itself, nothing from obs/pages/media, and nothing held the OBS password.
    expect(seen.errors).toEqual([]);
    expect(seen.asked.filter((address) => !address.startsWith(kit.origin + "/"))).toEqual([]);
    expect(seen.asked.filter((address) => /media|connection|controls/.test(address))).toEqual([]);
    const bodies = await Promise.all(seen.bodies);
    expect(bodies.length).toBeGreaterThan(10);
    expect(bodies.filter((text) => text.includes(PASSWORD))).toEqual([]);
    expect(await page.content()).not.toContain(PASSWORD);
  });

  test("a phone without the pairing token is told to pair and gets no keys", async ({ page }) => {
    const kit = await startKit();
    await page.goto(kit.origin + "/obs/pages/remote.html");
    await expect(page.getByRole("heading", { name: "Pair this device" })).toBeVisible();
    await expect(page).toHaveURL(kit.origin + APP);
    await expect(page.locator("#keypad")).toBeHidden();
    await expect(page.locator(".key")).toHaveCount(0);
    await page.screenshot({ path: `${PROOF}/remote-phone-unpaired.png`, fullPage: true });

    // The calls themselves refuse it, with or without a made-up token.
    expect((await page.request.get(kit.origin + "/api/state")).status()).toBe(401);
    expect((await page.request.post(kit.origin + "/api/press", { data: { key: "2" } })).status()).toBe(401);
    expect((await page.request.post(kit.origin + "/api/press", { data: { key: "2" }, headers: { "X-Kit-Token": "made-up" } })).status()).toBe(401);
    // A wrong token in the address is forgotten, not kept.
    await page.goto(kit.origin + "/obs/pages/remote.html#not-the-token");
    await expect(page.getByRole("heading", { name: "Pair this device" })).toBeVisible();
    expect(await page.evaluate(() => localStorage.getItem("kit-remote:token"))).toBeNull();
    // Nothing under obs/pages/media is served, even to a paired phone.
    expect((await page.request.get(kit.origin + "/obs/pages/media/README.md", { headers: { "X-Kit-Token": kit.token } })).status()).toBe(404);

    // The bare address with the token opens the app and pairs it. With no show planned it opens on Plan, and Keys is one tap away.
    await page.goto(kit.origin + "/#" + kit.token);
    await expect(page).toHaveURL(kit.origin + "/obs/pages/stage.html");
    await expect(page.getByRole("tab", { name: "Plan" })).toHaveAttribute("aria-selected", "true");
    await expect(page.locator("#pair")).toBeHidden();
    await page.getByRole("tab", { name: "Keys" }).click();
    await expect(page.locator(".key")).toHaveCount(KEYS);
    // A paired phone stays paired on a later visit to the old address, with no token in it.
    await page.goto(kit.origin + "/obs/pages/remote.html");
    await expect(page).toHaveURL(kit.origin + APP);
    await expect(page.locator("#keys-status")).toContainText("Connected to OBS. On air: Starting Soon.");
  });

  test("with OBS closed the page says so and its keys are off", async ({ page }) => {
    const kit = await startKit({ studio: true });
    await page.goto(kit.address);
    await expect(page.locator("#keys-status")).toContainText("Connected to OBS.");
    await expect(key(page, "Host")).toBeEnabled();
    kit.obs.kill();
    await expect(page.locator("#keys-status")).toContainText("Not connected to OBS.");
    await expect(page.locator(".key:enabled")).toHaveCount(0);
    await expect(page.locator(".key.live, .key.preview, .key.showing, .key.muted")).toHaveCount(0);
    await expect(take(page)).toBeHidden();
    await expect(page.locator("#keys-status")).toHaveClass("off");
    await page.screenshot({ path: `${PROOF}/remote-phone-obs-closed.png`, fullPage: true });
    // With the remote itself gone, it says that instead.
    kit.remote.kill();
    await expect(page.locator("#keys-status")).toContainText("Cannot reach the computer.");
  });

  test("while one request for the run waits, the page starts no other and gives it up after four seconds", async ({ page }) => {
    const kit = await startKit();
    await page.goto(kit.address);
    await expect(page.locator("#keys-status")).toContainText("Connected to OBS.");
    // From here /api/rundown, which says what OBS is doing, gets no answer, as when OBS has hung. Count the requests the page starts and how many are open at once.
    const started: number[] = [];
    const open = new Set<unknown>();
    let most = 0;
    page.on("request", (request) => {
      if (!request.url().endsWith("/api/rundown")) return;
      open.add(request);
      most = Math.max(most, open.size);
    });
    page.on("requestfinished", (request) => open.delete(request));
    page.on("requestfailed", (request) => open.delete(request));
    await page.route("**/api/rundown", () => {
      started.push(Date.now());
    });
    await expect.poll(() => started.length).toBe(1);
    // A key press is answered while that request waits.
    await key(page, "Host").click();
    await expect(key(page, "Host")).toHaveClass(/\blive\b/);
    // Three seconds on, the page has asked once. Without the guard it would have asked every second.
    await page.waitForTimeout(3000 - (Date.now() - started[0]));
    expect(started.length).toBe(1);
    // After about four seconds it gives that request up and asks again.
    await expect.poll(() => started.length, { timeout: 4000 }).toBe(2);
    expect(started[1] - started[0]).toBeGreaterThanOrEqual(3900);
    expect(started[1] - started[0]).toBeLessThan(6000);
    await expect(page.locator("#keys-status")).toContainText("Cannot reach the computer.", { timeout: 8000 });
    expect(most).toBe(1);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });

  test("a key press that gets no answer is given up after six seconds, and the page takes the next press and asks for the run again", async ({ page }) => {
    const kit = await startKit();
    await page.goto(kit.address);
    await expect(page.locator("#keys-status")).toContainText("Connected to OBS.");
    // The first press gets no answer, as when the Wi-Fi drops after it is sent. Later ones go through.
    const presses: number[] = [];
    await page.route("**/api/press", (route) => {
      presses.push(Date.now());
      if (presses.length > 1) return route.continue();
    });
    await key(page, "Host").click();
    await expect.poll(() => presses.length).toBe(1);
    // While it waits, another press is not sent, and after the look at the run that was already
    // on its way, no other is started: the press does not wait behind one.
    const looks: number[] = [];
    page.on("request", (request) => {
      if (request.url().endsWith("/api/rundown")) looks.push(Date.now());
    });
    await key(page, "Break").click();
    await page.waitForTimeout(1000);
    expect(presses.length).toBe(1);
    await page.waitForTimeout(2500);
    expect(looks.filter((at) => at > presses[0] + 200), "looks at the run started while the press waited").toEqual([]);
    // After about six seconds the page gives the press up, says so, and asks for the run again.
    const asked = page.waitForRequest((request) => request.url().endsWith("/api/rundown"), { timeout: 9000 });
    await expect(page.locator("#keys-note")).toHaveText("The computer did not answer. That key may or may not have been applied.", { timeout: 9000 });
    expect(Date.now() - presses[0]).toBeGreaterThanOrEqual(5900);
    await asked;
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    // The press is not sent again by itself, and the next key works.
    await key(page, "Break").click();
    await expect(key(page, "Break")).toHaveClass(/\blive\b/);
    expect(presses.length).toBe(2);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });

  test("opening the pairing address in a tab that already has the page pairs it", async ({ page }) => {
    const kit = await startKit();
    const seen = watch(page);
    // A tab that is not paired.
    await page.goto(kit.origin + "/obs/pages/remote.html");
    await expect(page.getByRole("heading", { name: "Pair this device" })).toBeVisible();
    await page.evaluate((address) => { location.href = address; }, kit.address);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    await expect(page.locator("#pair")).toBeHidden();
    await expect(page.locator(".key")).toHaveCount(KEYS);
    await expect(page).toHaveURL(kit.origin + APP);
    expect(await page.evaluate(() => localStorage.getItem("kit-remote:token"))).toBe(kit.token);

    // The same tab after --new-token: its token is refused, and the new address pairs it again.
    const old = kit.token;
    const address = await kit.newToken();
    expect(kit.token).not.toBe(old);
    await expect(page.getByRole("heading", { name: "Pair this device" })).toBeVisible();
    await page.evaluate((next) => { location.href = next; }, address);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    await expect(page.locator("#pair")).toBeHidden();
    await expect(page.locator(".key")).toHaveCount(KEYS);
    await expect(page).toHaveURL(kit.origin + APP);
    expect(await page.evaluate(() => localStorage.getItem("kit-remote:token"))).toBe(kit.token);
    await key(page, "Host").click();
    await expect(key(page, "Host")).toHaveClass(/\blive\b/);

    // A paired tab given the address again keeps working, with one set of keys.
    await page.evaluate((next) => { location.href = next; }, address);
    await expect(page).toHaveURL(kit.origin + APP);
    await expect(page.locator(".key")).toHaveCount(KEYS);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Host.");
    // The app's own address with the same token, where only the part after # changes: the page is not loaded again.
    await page.evaluate(() => ((window as any).sameTab = true));
    await page.evaluate((token) => { location.hash = token; }, kit.token);
    await expect(page).toHaveURL(kit.origin + APP);
    await key(page, "Break").click();
    await expect(key(page, "Break")).toHaveClass(/\blive\b/);
    await expect(page.locator(".key")).toHaveCount(KEYS);
    expect(await page.evaluate(() => (window as any).sameTab)).toBe(true);
    expect(seen.errors.filter((text) => !text.includes("401"))).toEqual([]);
  });

  test("an answer whose headers arrive and whose body never does is treated as no answer", async ({ page }) => {
    const kit = await startKit();
    const front = await stallingFront(kit);
    await page.goto(front.origin + "/obs/pages/remote.html#" + kit.token);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    // A press: status 200 and headers come back, the body stalls.
    front.stall.add("/api/press");
    const sent = Date.now();
    await key(page, "Host").click();
    await expect(page.locator("#keys-note")).toHaveText("The computer did not answer. That key may or may not have been applied.", { timeout: 9000 });
    expect(Date.now() - sent).toBeGreaterThanOrEqual(5900);
    // The page asks for state again and draws it. The stalled press never reached OBS.
    await page.waitForResponse((response) => response.url().endsWith("/api/rundown") && response.status() === 200);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    await expect(key(page, "Host")).toBeEnabled();
    // A poll: the same stall. The keys go off and the page says it cannot reach the computer.
    front.stall.clear();
    front.stall.add("/api/rundown");
    await expect(page.locator("#keys-status")).toContainText("Cannot reach the computer.", { timeout: 9000 });
    await expect(page.locator(".key:enabled")).toHaveCount(0);
    await expect(page.locator(".key.live")).toHaveCount(0);
    // When answers are whole again the page recovers.
    front.stall.clear();
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.", { timeout: 9000 });
    await key(page, "Host").click();
    await expect(key(page, "Host")).toHaveClass(/\blive\b/);
  });

  test("the deadlines hold in a browser that cannot cancel a request", async ({ page }) => {
    const kit = await startKit();
    await page.addInitScript(() => {
      delete (window as any).AbortController;
    });
    await page.goto(kit.address);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    expect(await page.evaluate(() => typeof (window as any).AbortController)).toBe("undefined");
    let hang = "/api/press";
    await page.route("**/api/*", (route) => {
      if (!route.request().url().endsWith(hang)) return route.continue();
    });
    await key(page, "Host").click();
    await expect(page.locator("#keys-note")).toHaveText("The computer did not answer. That key may or may not have been applied.", { timeout: 9000 });
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    hang = "/api/rundown";
    await expect(page.locator("#keys-status")).toContainText("Cannot reach the computer.", { timeout: 9000 });
    // The requests that were given up are still open in this browser. Their answers, when they come, are ignored.
    hang = "none";
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.", { timeout: 9000 });
    await key(page, "Break").click();
    await expect(key(page, "Break")).toHaveClass(/\blive\b/);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });

  test("pairing again while a poll and a press are waiting leaves one poll and one press at a time", async ({ page }) => {
    const kit = await startKit();
    await page.goto(kit.address);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    // Before pairing again, requests for the run and presses get no answer. After it, the first request for
    // the run is answered at once, later ones three and a half seconds late, and a press waits until the test lets it go.
    let paired = false, most = 0, stateAfter = 0, letGo = () => {};
    const held = new Promise<void>((done) => { letGo = done; });
    const firstAsked: number[] = [], pressesAfter: string[] = [];
    const open = new Set<unknown>();
    const settled = (request: unknown) => open.delete(request);
    page.on("requestfinished", settled);
    page.on("requestfailed", settled);
    await page.route("**/api/rundown", async (route) => {
      if (!paired) return void firstAsked.push(Date.now());
      open.add(route.request());
      most = Math.max(most, open.size);
      if (++stateAfter > 1) await new Promise((done) => setTimeout(done, 3500));
      await route.continue().catch(() => {});
    });
    let pressed = 0;
    await page.route("**/api/press", async (route) => {
      if (!paired) return void (pressed = Date.now());
      pressesAfter.push(route.request().postData() || "");
      await held;
      await route.continue().catch(() => {});
    });
    await expect.poll(() => firstAsked.length).toBe(1);
    await key(page, "Host").click();
    await expect.poll(() => pressed).toBeGreaterThan(0);

    // Pair again, with a new token, while both are waiting.
    const address = await kit.newToken();
    paired = true;
    await page.evaluate((next) => { location.href = next; }, address);
    await expect(page.locator(".key")).toHaveCount(KEYS);
    await expect(key(page, "Break")).toBeEnabled({ timeout: 6000 });
    expect(Date.now() - firstAsked[0], "paired again before the first poll's deadline").toBeLessThan(3000);
    // Wait past the deadline of the poll from before. Its ending must not let a second poll start beside the one now waiting.
    await page.waitForTimeout(Math.max(0, firstAsked[0] + 5200 - Date.now()));
    expect.soft(most, "requests for the run open at once, after the old poll's deadline").toBe(1);
    await key(page, "Break").click();
    await expect.poll(() => pressesAfter.length).toBe(1);
    // Wait past the deadline of the press from before. Its ending must not let a second press go beside the one now waiting.
    await page.waitForTimeout(Math.max(0, pressed + 6400 - Date.now()));
    await key(page, "Closing").click({ force: true });
    await page.waitForTimeout(400);
    expect.soft(pressesAfter, "a second press was sent while the first was waiting").toEqual(['{"key":"5","does":"scene","target":"Break"}']);
    expect.soft(most, "requests for the run open at once").toBeLessThanOrEqual(1);
    letGo();
    await expect(key(page, "Break")).toHaveClass(/\blive\b/);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Break.", { timeout: 9000 });
    expect(most, "requests for the run open at once").toBe(1);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });

  test("when OBS answers but cannot say what it is showing, the page says that", async ({ page }) => {
    const kit = await startKit();
    await page.route("**/api/rundown", async (route) => {
      const answer = await route.fetch();
      await route.fulfill({ response: answer, json: { ...(await answer.json()), obs: { connected: false, reason: "failed" }, screen: { safe: false } } });
    });
    await page.goto(kit.address);
    await expect(page.locator("#keys-status")).toHaveText("OBS is open but cannot say what it is showing yet. It may still be starting. The remote keeps asking.");
    await expect(page.locator(".key")).toHaveCount(KEYS);
    await expect(page.locator(".key:enabled")).toHaveCount(0);
    await expect(page.locator("#keys-status")).toHaveClass("off");
  });
});

test.describe("on a desktop", () => {
  test.use({ viewport: DESKTOP });

  test("the same page at 1440, with Studio Mode off: a scene key goes live at once and there is no Take", async ({ page }) => {
    const kit = await startKit();
    const seen = watch(page);
    await page.goto(kit.address);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    await expect(page.locator(".key")).toHaveCount(KEYS);
    await expect(take(page)).toBeHidden();
    await expect(page.locator(".key.preview")).toHaveCount(0);

    await key(page, "Screen Share").click();
    await expect(key(page, "Screen Share")).toHaveClass(/\blive\b/);
    await expect(page.locator(".key.live")).toHaveCount(1);
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Screen Share.");
    await key(page, "LT: Run sheet").click();
    await expect(key(page, "LT: Run sheet")).toHaveClass(/\bshowing\b/);
    await page.locator('.key[data-does="mic"]').click();
    await expect(page.locator('.key[data-does="mic"]')).toHaveClass(/\bmuted\b/);

    // Five keys across, as on the Stream Deck, in a column that stays readable on a wide screen.
    const tops = await page.locator("#page-scenes .key").evaluateAll((keys) => keys.map((k) => Math.round(k.getBoundingClientRect().top)));
    expect(new Set(tops.slice(0, 5)).size).toBe(1);
    expect(tops[5]).toBeGreaterThan(tops[0]);
    expect(await page.locator("#keypad").evaluate((el) => el.getBoundingClientRect().width)).toBeLessThanOrEqual(880);
    await page.screenshot({ path: `${PROOF}/remote-desktop.png`, fullPage: true });
    expect(seen.errors).toEqual([]);
  });
});
