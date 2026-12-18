/**
 * One app: the Stage app (obs/pages/stage.html) is the only address the remote prints, with the
 * tabs Plan, Service and Keys. It is served by tools/remote.py with a stand-in OBS
 * (tools/fake_obs.py) behind it. It never touches a real OBS, the kit's own obs/pages/media folder
 * or port 8770: the remote's token, show, run and clock files are in a temporary folder.
 *
 * What it proves, at 375 and 1440 wide:
 * - The remote prints one address, the app's, and does not print the phone remote's old one.
 * - The first screen says what to do next in one line, from the state of the show, and the app
 *   opens on the tab that line points to: with no show planned, on Plan ("Plan your show"); with a
 *   show planned and not started, on Service ("Run the show"); in the middle of a run, on Service,
 *   on the current part. From another tab the line has a button that goes there.
 * - Moving between Plan, Service and Keys keeps the run where it is, loads the page once, and
 *   never asks to pair again. The run is asked for on every tab. A part put on air from Service is
 *   the key marked on air on Keys.
 * - With Keys open the app asks for the run once a second and for nothing else: the keys are drawn
 *   from what that answer says OBS is doing, and the app never asks for OBS's state by itself.
 * - A phone left on Keys, or on Plan, sees the line and the clock in the header follow the show
 *   as another device plans it, starts it, moves it on and ends it, with nothing pressed on the phone.
 * - The phone remote's old address (obs/pages/remote.html) opens the app on Keys, paired, even in
 *   the middle of a run, and an address that names a tab opens on it.
 * - At an address that names a tab, a first look at the run that is answered late, after a press
 *   has been answered, is dropped: the page keeps the part the press moved to.
 * - With a show planned and OBS not connected, the line says to open or reconnect OBS. It says to
 *   press Next item once OBS is connected and that button works.
 * - After the last part the line points to planning the next show.
 * - The Keys tab says a Stream Deck with the kit's profile has the same keys.
 * - Every tab can be reached and fits a 390-wide phone and a 320-wide OBS dock; the tab row scrolls sideways when it is wider.
 * - Every program a test starts has stopped by the end of that test.
 *
 * Screenshots land in test-results/proof/ (gitignored) as a side effect: each tab and each of the
 * three first screens, at 375 and 1440.
 */
import { expect, test, type Page } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-app_4Tq8";
const WIDTHS = [
  { name: "375", viewport: { width: 375, height: 812 } },
  { name: "1440", viewport: { width: 1440, height: 900 } },
];
// The show is on 6 December 2026, 7 pm to 8 pm, on the clock of the device that plans it.
const STARTS = "2026-12-06T19:00:00-06:00";
const ENDS = "2026-12-06T20:00:00-06:00";
const T0 = Date.parse(STARTS) / 1000;
const TITLE = "chat with sparklehat";
const ANSWERS = { title: TITLE, host: "Charlie", handle: "@sparklehat" };
const LIVE = "rgb(213, 53, 59)";

test.use({ timezoneId: "America/Chicago", locale: "en-US" });

type Kit = {
  origin: string; address: string; old: string; token: string; printed: string;
  at: (seconds: number) => void;
  call: (method: string, path: string, body?: unknown) => Promise<{ status: number; data: any }>;
  plan: () => Promise<void>;
  next: (believed: string | null) => Promise<void>;
  obsOff: () => Promise<void>;
  obsOn: () => Promise<void>;
  stop: () => Promise<void>;
};
const running: Kit[] = [];
const children: ChildProcess[] = [];
// A run that is cut short still stops the programs it started.
process.on("exit", () => children.forEach((child) => child.kill("SIGKILL")));

/** Waits for the program's output to match. */
function said(child: ChildProcess, pattern: RegExp): Promise<{ match: RegExpMatchArray; output: () => string }> {
  return new Promise((done, fail) => {
    let output = "", found = false;
    const timer = setTimeout(() => fail(new Error("no start line in: " + output)), 20_000);
    const read = (chunk: Buffer) => {
      output += chunk.toString();
      const match = output.match(pattern);
      if (match && !found) {
        found = true;
        clearTimeout(timer);
        done({ match, output: () => output });
      }
    };
    child.stdout!.on("data", read);
    child.stderr!.on("data", read);
    child.on("exit", () => fail(new Error("stopped early: " + output)));
  });
}

/** Stops a program and waits until it has gone. Resolves false if it would not go. */
function gone(child: ChildProcess): Promise<boolean> {
  if (child.exitCode !== null || child.signalCode !== null) return Promise.resolve(true);
  return new Promise((done) => {
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      done(false);
    }, 5000);
    child.once("exit", () => {
      clearTimeout(timer);
      done(true);
    });
    child.kill();
  });
}

/** A stand-in OBS and a remote pointed at it, each on a free port, with their own temporary files and a clock the test sets. */
async function startKit(): Promise<Kit> {
  const folder = mkdtempSync(join(tmpdir(), "kit-app-"));
  const clock = join(folder, "clock");
  const at = (seconds: number) => {
    // Written beside the file and moved into place, so the remote never reads it half written.
    writeFileSync(clock + ".next", String(T0 + seconds));
    renameSync(clock + ".next", clock);
  };
  at(-600);
  const started: ChildProcess[] = [];
  const start = (args: string[]) => {
    const child = spawn("python3", args, { cwd: ROOT });
    started.push(child);
    children.push(child);
    return child;
  };
  // Listed before anything is waited for, so a start that fails part-way is still stopped.
  const kit = {
    at,
    stop: async () => {
      const stopped = await Promise.all(started.map(gone));
      rmSync(folder, { recursive: true, force: true });
      expect(stopped, "every program the test started stopped when asked").toEqual(started.map(() => true));
    },
  } as Kit;
  running.push(kit);
  let obs = start(["tools/fake_obs.py", "--password", PASSWORD]);
  const obsPort = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/)).match[1]);
  expect(obsPort, "never the real OBS port").not.toBe(4455);
  writeFileSync(join(folder, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port: obsPort, password: PASSWORD })};\n`);
  const remote = start(["tools/remote.py", "--port", "0", "--connection-file", join(folder, "connection.js"), "--token-file", join(folder, "remote.json"), "--clock-file", clock]);
  // Everything it prints at the start, up to the line that says how to stop it.
  const { match: [printed] } = await said(remote, /^[\s\S]*Press Control \+ C to stop\./);
  const match = printed.match(/(http:\/\/127\.0\.0\.1:(\d+))\/obs\/pages\/stage\.html#(\S+)/);
  if (!match) throw new Error("the remote printed no address for the app: " + printed);
  expect(Number(match[2]), "never the owner's remote port").not.toBe(8770);
  const call = async (method: string, path: string, body?: unknown) => {
    const answer = await fetch(match[1] + path, {
      method, headers: { "X-Kit-Token": match[3], ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined,
    });
    return { status: answer.status, data: await answer.json() };
  };
  return Object.assign(kit, {
    origin: match[1], address: match[0], old: `${match[1]}/obs/pages/remote.html#${match[3]}`, token: match[3], printed, call,
    // The Ministry stream plan from the answers, trimmed to fit the hour, saved as the page saves it.
    plan: async () => {
      const draft = await call("POST", "/api/plan", { show: { schemaVersion: 1, profile: ANSWERS, timing: { startsAt: STARTS, endsAt: ENDS } }, template: "ministry-stream" });
      draft.data.show.plan.find((part: any) => part.itemId === "play").durationSeconds = 18 * 60;
      expect((await call("PUT", "/api/show", draft.data.show)).status).toBe(200);
    },
    // Next item, as another device presses it.
    next: async (believed: string | null) => {
      expect((await call("POST", "/api/rundown", { command: "rundown.next", itemId: believed })).status).toBe(200);
    },
    // OBS is closed, and opened again on the port it had. The one that is opened is stopped with the rest.
    obsOff: async () => {
      expect(await gone(obs)).toBe(true);
    },
    obsOn: async () => {
      obs = start(["tools/fake_obs.py", "--port", String(obsPort), "--password", PASSWORD]);
      await said(obs, /listening on 127\.0\.0\.1:(\d+)/);
    },
  });
}

test.afterEach(async () => {
  while (running.length) await running.pop()!.stop();
});

/** Page errors, every address the page asked for, and every answer's status. */
function watch(page: Page) {
  const seen = { errors: [] as string[], asked: [] as string[], refused: [] as string[], loads: 0 };
  page.on("pageerror", (error) => seen.errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") seen.errors.push(message.text());
  });
  page.on("request", (request) => seen.asked.push(new URL(request.url()).pathname));
  page.on("response", (response) => {
    if (response.status() === 401) seen.refused.push(response.url());
  });
  page.on("load", () => seen.loads++);
  return seen;
}

const tab = (page: Page, name: string) => page.getByRole("tab", { name });
const selected = (page: Page) => page.locator('[role="tab"][aria-selected="true"]');
const line = (page: Page) => page.locator("#todo-text");
const go = (page: Page) => page.locator("#todo-go");
const key = (page: Page, target: string) => page.locator(`#pages .key[data-target="${target}"]`);
/** The line is the first thing on the page under the show's name, above the tabs, and nothing is wider than the window. */
async function laidOut(page: Page, width: number) {
  const [todo, tabs] = [await page.locator("#todo").boundingBox(), await page.locator("#tabs").boundingBox()];
  expect(todo!.y + todo!.height, "the line is above the tabs").toBeLessThanOrEqual(tabs!.y);
  expect(todo!.y, "and on the first screen").toBeLessThan(160);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
}

for (const size of WIDTHS) {
  test.describe(`at ${size.name} wide`, () => {
    test.use({ viewport: size.viewport });

    test("with no show planned the app opens on Plan and its first line says to plan the show", async ({ page }) => {
      const kit = await startKit();
      // One address: the app's, named as the app. The phone remote's old address is not printed.
      expect(kit.printed.match(/http:\/\//g)).toHaveLength(1);
      expect(kit.printed).toContain(`The app, on this computer: ${kit.address}`);
      expect(kit.printed).not.toContain("remote.html");
      const seen = watch(page);
      await page.goto(kit.address);
      await expect(selected(page)).toHaveText("Plan");
      await expect(page.getByRole("tab")).toHaveText(["Status", "Worship", "Service", "Keys", "Presentations", "Presenter", "Plan", "Setup"]);
      await expect(line(page)).toHaveText("No show is planned yet. Plan your show: answer the four questions, then save.");
      await expect(go(page)).toBeHidden();
      await expect(page.locator("#question")).toHaveText("Who is hosting?");
      await laidOut(page, size.viewport.width);
      await page.screenshot({ path: `${PROOF}/app-first-no-show-${size.name}.png` });
      // From another tab the line has a button that goes to Plan.
      await tab(page, "Keys").click();
      await expect(line(page)).toHaveText("No show is planned yet.");
      await expect(go(page)).toHaveText("Plan your show");
      await go(page).click();
      await expect(selected(page)).toHaveText("Plan");
      await expect(page.locator("#plan")).toBeVisible();
      await expect(page.locator("#keypad")).toBeHidden();
      expect(seen.errors).toEqual([]);
    });

    test("with a show planned and not started the app opens on Service and its first line says to run the show", async ({ page }) => {
      const kit = await startKit();
      await kit.plan();
      const seen = watch(page);
      await page.goto(kit.address);
      await expect(selected(page)).toHaveText("Service");
      await expect(line(page)).toHaveText(`The show is planned. Run the show: press Next item to start.`);
      await expect(go(page)).toBeHidden();
      await expect(page.locator("#show")).toHaveText(TITLE);
      await expect(page.locator("#now-title")).toHaveText("Ready to start");
      await expect(page.getByRole("button", { name: "Next item" })).toBeEnabled();
      await laidOut(page, size.viewport.width);
      await page.screenshot({ path: `${PROOF}/app-first-planned-${size.name}.png` });
      // From Plan the line has a button that goes to Service.
      await tab(page, "Plan").click();
      await expect(page.locator(".part-title")).toHaveCount(7);
      await expect(line(page)).toHaveText(`The show is planned.`);
      await expect(go(page)).toHaveText("Run the show");
      await page.screenshot({ path: `${PROOF}/app-tab-plan-${size.name}.png`, fullPage: true });
      await go(page).click();
      await expect(selected(page)).toHaveText("Service");
      await expect(page.locator("#now-title")).toHaveText("Ready to start");
      expect(seen.errors).toEqual([]);
    });

    test("in the middle of a run the app opens on Service on the current part, and moving between the tabs keeps the run and the pairing", async ({ page }) => {
      const kit = await startKit();
      await kit.plan();
      kit.at(0);
      await kit.next(null);
      kit.at(300);
      await kit.next("starting-soon");
      kit.at(420);
      const seen = watch(page);
      await page.goto(kit.address);
      await expect(selected(page)).toHaveText("Service");
      await expect(line(page)).toHaveText(`The show is running. It is on part 2 of 7, Welcome.`);
      await expect(go(page)).toBeHidden();
      await expect(page.locator("#now-title")).toHaveText("Welcome");
      await expect(page.locator("#now-label")).toHaveText("Now, part 2 of 7");
      await expect(page.locator("#time-used")).toHaveText("2:00 of 5:00");
      await laidOut(page, size.viewport.width);
      await page.screenshot({ path: `${PROOF}/app-first-running-${size.name}.png` });
      await page.screenshot({ path: `${PROOF}/app-tab-service-${size.name}.png`, fullPage: true });
      await page.evaluate(() => ((window as any).sameTab = true));

      // Keys: the kit's keys, with the scene the run put on air marked. The line still says the show is running.
      await tab(page, "Keys").click();
      await expect(selected(page)).toHaveText("Keys");
      await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Host.");
      await expect(key(page, "Host").first()).toHaveClass(/\blive\b/);
      expect(await key(page, "Host").first().evaluate((el) => getComputedStyle(el).backgroundColor)).toBe(LIVE);
      await expect(page.locator("#deck")).toHaveText("A Stream Deck with the kit's profile has these keys too: the kit's scenes, overlays, Take and mic mute.");
      await expect(line(page)).toHaveText(`The show is running.`);
      await expect(go(page)).toHaveText("Go to the show");
      await expect(page.locator("#service")).toBeHidden();
      await laidOut(page, size.viewport.width);
      await page.screenshot({ path: `${PROOF}/app-tab-keys-${size.name}.png`, fullPage: true });
      // While Keys is showing the page asks for the run, which says what OBS is doing. Nothing else.
      await page.waitForResponse((response) => response.url().endsWith("/api/rundown"));
      seen.asked.length = 0;
      await page.waitForResponse((response) => response.url().endsWith("/api/rundown"));
      await page.waitForResponse((response) => response.url().endsWith("/api/rundown"));
      expect(seen.asked.filter((path) => path !== "/api/rundown")).toEqual([]);
      // A key pressed here changes OBS, as it did on the phone remote.
      await key(page, "LT: Prompt").first().click();
      await expect(key(page, "LT: Prompt").first()).toHaveClass(/\bshowing\b/);

      // Plan: the saved plan. Then back to Service: the same part, with its clock still running.
      await tab(page, "Plan").click();
      await expect(page.locator(".part-title")).toHaveCount(7);
      await expect(page.locator("#keypad")).toBeHidden();
      kit.at(480);
      await tab(page, "Service").click();
      await expect(page.locator("#now-title")).toHaveText("Welcome");
      await expect(page.locator("#time-used")).toHaveText("3:00 of 5:00");
      await expect(line(page)).toHaveText(`The show is running. It is on part 2 of 7, Welcome.`);
      // While Service is showing the page asks for the run and not for the keys' state.
      await page.waitForResponse((response) => response.url().endsWith("/api/rundown"));
      seen.asked.length = 0;
      await page.waitForResponse((response) => response.url().endsWith("/api/rundown"));
      await page.waitForResponse((response) => response.url().endsWith("/api/rundown"));
      expect(seen.asked.filter((path) => path !== "/api/rundown")).toEqual([]);

      // Next item on Service puts the next part on air, and Keys shows that scene on air.
      await page.getByRole("button", { name: "Next item" }).click();
      await expect(page.locator("#now-title")).toHaveText("Scripture and clip");
      await expect(line(page)).toHaveText(`The show is running. It is on part 3 of 7, Scripture and clip.`);
      await tab(page, "Keys").click();
      await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Watch / Discuss.");
      await expect(key(page, "Watch / Discuss").first()).toHaveClass(/\blive\b/);
      await expect(page.locator("#pages .key.live")).toHaveCount(1);
      // The line's button goes back to the show, still on that part.
      await go(page).click();
      await expect(selected(page)).toHaveText("Service");
      await expect(page.locator("#now-title")).toHaveText("Scripture and clip");
      expect((await kit.call("GET", "/api/rundown")).data.current.itemId).toBe("scripture-clip");

      // All of that in one page, loaded once, never asked to pair again and never refused.
      expect(await page.evaluate(() => (window as any).sameTab)).toBe(true);
      expect(seen.loads).toBe(1);
      expect(seen.refused).toEqual([]);
      await expect(page.locator("#pair")).toBeHidden();
      await expect(page).toHaveURL(kit.origin + "/obs/pages/stage.html");
      expect(await page.evaluate(() => localStorage.getItem("kit-remote:token"))).toBe(kit.token);
      expect(seen.errors).toEqual([]);
    });
  });
}

test.describe("on a phone", () => {
  test.use({ viewport: WIDTHS[0].viewport });

  test("the phone remote's old address opens the app on Keys, paired, even in the middle of a run", async ({ page }) => {
    const kit = await startKit();
    await kit.plan();
    kit.at(0);
    await kit.next(null);
    const seen = watch(page);
    await page.goto(kit.old);
    await expect(page).toHaveURL(kit.origin + "/obs/pages/stage.html?tab=keys");
    await expect(selected(page)).toHaveText("Keys");
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    await expect(page.locator("#pair")).toBeHidden();
    expect(await page.evaluate(() => localStorage.getItem("kit-remote:token"))).toBe(kit.token);
    await expect(line(page)).toHaveText(`The show is running.`);
    await go(page).click();
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    // A phone that was paired before opens the old address with no token in it, and is still paired.
    await page.goto(kit.origin + "/obs/pages/remote.html");
    await expect(selected(page)).toHaveText("Keys");
    await expect(key(page, "Starting Soon").first()).toHaveClass(/\blive\b/);
    expect(seen.refused).toEqual([]);
    expect(seen.errors).toEqual([]);
  });

  test("a phone left on Keys sees the line and the clock follow the show as another device plans it, runs it and ends it", async ({ page }) => {
    const kit = await startKit();
    const seen = watch(page);
    await page.goto(kit.old);
    await expect(selected(page)).toHaveText("Keys");
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    await expect(line(page)).toHaveText("No show is planned yet.");
    await expect(go(page)).toHaveText("Plan your show");
    // Another device saves a plan. Nothing is pressed on the phone from here on.
    await kit.plan();
    await expect(line(page)).toHaveText("The show is planned.");
    await expect(go(page)).toHaveText("Run the show");
    await expect(page.locator("#show")).toHaveText(TITLE);
    await expect(page.locator("#clock")).toHaveText("");
    // Another device starts the show and moves to part 2. The clock in the header runs.
    kit.at(0);
    await kit.next(null);
    kit.at(300);
    await kit.next("starting-soon");
    kit.at(900);
    await expect(line(page)).toHaveText("The show is running.");
    await expect(go(page)).toHaveText("Go to the show");
    await expect(page.locator("#clock")).toHaveText("15:00");
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Host.");
    kit.at(960);
    await expect(page.locator("#clock")).toHaveText("16:00");
    // Another device presses Next item through the last part.
    kit.at(1800);
    let believed = "welcome";
    for (const part of ["scripture-clip", "discuss", "play", "prayer", "closing"]) {
      await kit.next(believed);
      believed = part;
    }
    await kit.next(believed);
    expect((await kit.call("GET", "/api/rundown")).data.run.over).toBe(true);
    await expect(line(page)).toHaveText("The show is over.");
    await expect(go(page)).toHaveText("Plan the next show");
    await expect(page.locator("#clock")).toHaveText("30:00");
    // The same on Plan: the line follows a run that another device starts again.
    await go(page).click();
    await expect(selected(page)).toHaveText("Plan");
    await expect(line(page)).toHaveText("The show is over. Plan the next show: change the date, then save.");
    expect((await kit.call("POST", "/api/rundown", { command: "rundown.reset", itemId: null })).status).toBe(200);
    await expect(line(page)).toHaveText("The show is planned.");
    await expect(go(page)).toHaveText("Run the show");
    await expect(selected(page)).toHaveText("Plan");
    // The page was never loaded again: it followed the show by asking.
    expect(seen.loads).toBe(1);
    expect(seen.refused).toEqual([]);
    expect(seen.errors).toEqual([]);
  });

  test("with Keys open the app asks for the run once a second and never for OBS's state, and the keys follow OBS from that answer", async ({ page }) => {
    const kit = await startKit();
    await kit.plan();
    const seen = watch(page);
    await page.goto(kit.old);
    await expect(selected(page)).toHaveText("Keys");
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
    await expect(key(page, "Host").first()).toBeEnabled();
    // Three answers on: one request for the run each second, and no other request of any kind.
    await page.waitForResponse((response) => response.url().endsWith("/api/rundown"));
    seen.asked.length = 0;
    const from = Date.now();
    for (let n = 0; n < 3; n++) await page.waitForResponse((response) => response.url().endsWith("/api/rundown"));
    const asked = [...seen.asked], seconds = (Date.now() - from) / 1000;
    expect(asked.filter((path) => path !== "/api/rundown"), "nothing but the run is asked for").toEqual([]);
    expect(asked.length, `requests for the run in ${seconds} s`).toBeLessThanOrEqual(Math.ceil(seconds) + 1);
    // Another device starts the show and moves it to part 2. The keys follow, from the run's answer.
    kit.at(0);
    await kit.next(null);
    await kit.next("starting-soon");
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Host.");
    await expect(key(page, "Host").first()).toHaveClass(/\blive\b/);
    await expect(page.locator("#pages .key.live")).toHaveCount(1);
    // A key pressed here is answered, and the next answers keep its mark.
    await key(page, "LT: Prompt").first().click();
    await expect(key(page, "LT: Prompt").first()).toHaveClass(/\bshowing\b/);
    for (let n = 0; n < 2; n++) await page.waitForResponse((response) => response.url().endsWith("/api/rundown"));
    await expect(key(page, "LT: Prompt").first()).toHaveClass(/\bshowing\b/);
    // While the computer cannot draw the run, its answer still says what OBS is doing, and the keys follow it.
    await page.route("**/api/rundown", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const answer = await route.fetch();
      await route.fulfill({ status: 500, headers: answer.headers(), json: { error: "The computer could not work out where the run is.", itemId: "welcome", obs: (await answer.json()).obs } });
    });
    await kit.next("welcome");
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Watch / Discuss.");
    await expect(key(page, "Watch / Discuss").first()).toHaveClass(/\blive\b/);
    await page.unrouteAll({ behavior: "ignoreErrors" });
    // With OBS closed the keys go off, and they come back when it is open again.
    await kit.obsOff();
    await expect(page.locator("#keys-status")).toContainText("Not connected to OBS.", { timeout: 15_000 });
    await expect(page.locator("#pages .key:enabled")).toHaveCount(0);
    await kit.obsOn();
    await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.", { timeout: 15_000 });
    await expect(key(page, "Host").first()).toBeEnabled();
    expect(seen.asked, "the page never asked for OBS's state by itself").not.toContain("/api/state");
    expect(seen.errors.filter((text) => !text.includes("500"))).toEqual([]);
  });

  test("a first look at the run that is answered after a press does not put back the part before the press", async ({ page }) => {
    const kit = await startKit();
    await kit.plan();
    kit.at(0);
    // The first look at the run is read at once, while the show has not started, and its answer is
    // held for three seconds. Every later look gets no answer, so what the page shows at the end is
    // what the held answer and the presses left there.
    let looks = 0, late = false;
    await page.route("**/api/rundown", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      if (++looks > 1) return;
      const answer = await route.fetch();
      await new Promise((done) => setTimeout(done, 3000));
      late = true;
      await route.fulfill({ response: answer }).catch(() => {});
    });
    const seen = watch(page);
    await page.goto(`${kit.origin}/obs/pages/stage.html?tab=service#${kit.token}`);
    await expect(selected(page)).toHaveText("Service");
    // Safe scene is never off. Its answer draws the run, and then Next item starts the show.
    await page.getByRole("button", { name: "Safe scene" }).click();
    await expect(page.locator("#now-title")).toHaveText("Ready to start");
    await page.getByRole("button", { name: "Next item" }).click();
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    expect(late, "the presses were answered before the first look was").toBe(false);
    // The held answer arrives. It says the show has not started, and it is not drawn.
    await expect.poll(() => late, { timeout: 8000 }).toBe(true);
    await page.waitForTimeout(500);
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    await expect(line(page)).toHaveText("The show is running. It is on part 1 of 7, Starting soon.");
    // So the next press says the part the show is on, and the show moves to part 2.
    const pressed = page.waitForRequest((request) => request.url().endsWith("/api/rundown") && request.method() === "POST");
    await page.getByRole("button", { name: "Next item" }).click();
    expect((await pressed).postDataJSON()).toEqual({ command: "rundown.next", itemId: "starting-soon" });
    await expect(page.locator("#now-title")).toHaveText("Welcome");
    expect((await kit.call("GET", "/api/rundown")).data.current.itemId).toBe("welcome");
    await page.unrouteAll({ behavior: "ignoreErrors" });
    expect(seen.errors).toEqual([]);
  });

  test("with a show planned and OBS not connected the line says to open OBS, and says to press Next item once OBS is connected", async ({ page }) => {
    const kit = await startKit();
    await kit.plan();
    await kit.obsOff();
    const seen = watch(page);
    await page.goto(kit.address);
    await expect(selected(page)).toHaveText("Service");
    const next = page.getByRole("button", { name: "Next item" });
    await expect(page.locator("#status")).toContainText("Not connected to OBS.", { timeout: 15_000 });
    await expect(next).toBeDisabled();
    await expect(page.locator("#why")).toHaveText("Next item works once OBS is connected.");
    await expect(line(page)).toHaveText("The show is planned. OBS is not connected, so the show cannot start yet. Open or reconnect OBS on the computer.");
    await expect(line(page)).not.toContainText("press Next item");
    await page.screenshot({ path: `${PROOF}/app-first-planned-obs-off-375.png` });
    // From another tab the line is the short one, with its button, as before.
    await tab(page, "Keys").click();
    await expect(line(page)).toHaveText("The show is planned.");
    await expect(go(page)).toHaveText("Run the show");
    await go(page).click();
    // OBS is opened. The remote connects by itself, Next item works, and the line says to press it.
    await kit.obsOn();
    await expect(next).toBeEnabled({ timeout: 15_000 });
    await expect(line(page)).toHaveText("The show is planned. Run the show: press Next item to start.");
    await next.click();
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    expect(seen.errors).toEqual([]);
  });

  test("an address that names a tab opens on it, and one that names no tab the app has follows the show", async ({ page }) => {
    const kit = await startKit();
    await kit.plan();
    await page.goto(`${kit.origin}/obs/pages/stage.html?tab=plan#${kit.token}`);
    await expect(selected(page)).toHaveText("Plan");
    await expect(page.locator(".part-title")).toHaveCount(7);
    await expect(line(page)).toHaveText(`The show is planned.`);
    await expect(go(page)).toHaveText("Run the show");
    // The mixer is not a tab yet, so its name is not one the app opens on.
    await page.goto(`${kit.origin}/obs/pages/stage.html?tab=mixer`);
    await expect(selected(page)).toHaveText("Service");
    await expect(page.getByRole("tab")).toHaveText(["Status", "Worship", "Service", "Keys", "Presentations", "Presenter", "Plan", "Setup"]);
  });

  test("after the last part the line says the show is over and points to planning the next one", async ({ page }) => {
    const kit = await startKit();
    await kit.plan();
    kit.at(0);
    let believed: string | null = null;
    for (const part of ["starting-soon", "welcome", "scripture-clip", "discuss", "play", "prayer", "closing"]) {
      await kit.next(believed);
      believed = part;
    }
    await kit.next(believed);
    await page.goto(kit.address);
    await expect(selected(page)).toHaveText("Service");
    await expect(page.locator("#now-title")).toHaveText("The show is over");
    await expect(line(page)).toHaveText(`The show is over.`);
    await expect(go(page)).toHaveText("Plan the next show");
    await go(page).click();
    await expect(selected(page)).toHaveText("Plan");
    await expect(line(page)).toHaveText(`The show is over. Plan the next show: change the date, then save.`);
  });
});

for (const width of [390, 320]) {
  test(`every tab can be reached and fits ${width === 390 ? "a 390-wide phone" : "a 320-wide OBS dock"}`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 700 });
    const kit = await startKit();
    await kit.plan();
    kit.at(0);
    await kit.next(null);
    await page.goto(kit.address);
    for (const name of ["Status", "Worship", "Service", "Keys", "Presentations", "Presenter", "Plan", "Setup"]) {
      await tab(page, name).click();
      await expect(selected(page)).toHaveText(name);
      if (name === "Keys") {
        await expect(page.locator("#keys-status")).toHaveText("Connected to OBS. On air: Starting Soon.");
        // Three keys across, each big enough for a thumb, and none wider than its column.
        const boxes = await page.locator("#page-scenes .key:visible").evaluateAll((keys) => keys.map((k) => k.getBoundingClientRect()).map((r) => [Math.round(r.left), Math.round(r.width), Math.round(r.height)]));
        expect(new Set(boxes.map(([left]) => left)).size).toBe(3);
        expect(boxes.every(([, wide, tall]) => wide >= 84 && tall >= 84), JSON.stringify(boxes)).toBe(true);
      }
      if (name === "Plan") await expect(page.locator(".part-title")).toHaveCount(7);
      expect(await page.evaluate(() => document.documentElement.scrollWidth), `${name} at ${width}`).toBeLessThanOrEqual(width);
      await page.screenshot({ path: `${PROOF}/app-tab-${name.toLowerCase()}-${width}.png`, fullPage: true });
    }
  });
}
