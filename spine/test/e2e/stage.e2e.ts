/**
 * The Stage app (obs/pages/stage.html), served by tools/remote.py the way a phone, the OBS dock
 * and a desktop browser get it, with a stand-in OBS (tools/fake_obs.py) behind it. It never
 * touches a real OBS, the kit's own obs/pages/media folder, or port 8770: the remote's token,
 * show, run and clock files are in a temporary folder. The remote reads the time from the clock
 * file, so a whole show and an over-time show run here without waiting.
 *
 * What it proves, at 375 and 1440 wide:
 * - Plan: a show is planned by answering four questions and pressing Save. The Ministry stream
 *   template fills real words from the answers, each part says what viewers see in plain words
 *   and never names an OBS scene, the parts are added up against the end time with an offer to
 *   shorten the longest part, and the board name stops at 16 letters with a counter. The saved
 *   show file holds the OBS scene the app picked for each part.
 * - Service: the whole show is run with the Next item button and nothing else. Each press puts
 *   that part's scene on air in OBS, the page shows the part, the time used and left, what viewers
 *   see and what is next, the list shows what each part took beside what was planned, and the
 *   footer shows the planned end and the projected finish. After the last part the show is over.
 * - An over-time show: the part's time turns to "over", the footer says how far behind the show
 *   will finish, and Plan offers to shorten the longest part.
 * - Safe scene puts the holding card on air at once, the page says so, and one button puts the
 *   part back.
 * - A press from a page that has fallen behind (a second device moved the show) does nothing in
 *   OBS and the page says the show had already moved.
 * - With Studio Mode on, Next item still puts the part on air at once, with its graphics, and
 *   leaves Preview alone. The Service tab has no Take button and says nothing about Preview.
 * - When the computer cannot work out where the run is, the page says so and Start again still
 *   clears the run.
 * - The run sheet graphic with a plan longer than its page: it shows as many rows as fit, around
 *   the current part, so Now and the part after it are never cut off.
 * - Plan's offer to shorten the longest part goes away the moment the draft changes, and an
 *   offer worked out for an earlier draft cannot be taken.
 * - The six keys show and hide the kit's overlays. The page has no control that starts or ends a
 *   broadcast, the primary buttons are 64 px tall, nothing on the page is red and nothing moves.
 * - Without the pairing token the page asks to be paired and shows no plan and no controls.
 * - A part changed after a save, in the editor that was already open, is written by the next save,
 *   and Remove still removes it.
 * - The Run sheet key's graphic lists the planned parts by their board names and marks the current
 *   part Now, and the Guest name key's graphic shows the guest planned in the app and never the
 *   host. With no guest planned that key stays off. The graphics are the kit's pages opened from a
 *   file at the addresses the shipped scene collection gives them, as OBS opens them.
 * - A second show: after one show has been run to its end, the same plan saved with next week's
 *   date opens Service on "Ready to start", and Next item alone runs it against the new end time.
 * - A part whose board name is emptied goes on the run sheet graphic by the first 16 letters of
 *   its title, and the field says so.
 * - A part added on a slow link right after an edit, or edited while it is being added, is added,
 *   and the edit is kept.
 * - Remove and Move down change the list on screen at once, while the computer is slow to answer
 *   and while it refuses the plan for another part's empty title, and a double tap counts once:
 *   a part that was never opened is never removed.
 * - With Studio Mode on, the button shown after Safe scene puts the part back on air.
 * - A run left on a part for hours (its planned length plus two hours) does not go on by itself:
 *   in place of Next item and Back the page shows what part the run is on and when it started,
 *   with "Carry on from <part>" and "Start over", both 64 px tall, at 375 and 1440 wide. Safe
 *   scene works from there. Carry on brings Next item and Back back with the same part and times,
 *   and Start over goes back to before the first part.
 * - Safe scene works from a page that has fallen behind another device, and after the page was
 *   last told OBS was not connected.
 * - While a run is old the page prints none of its day-old figures (time over, time behind) and
 *   has one way to start over, in the block.
 * - A show saved from Plan in the middle of its run with the start five minutes later stays on
 *   its part. A save that moves it to another day says the run is not used for that show.
 * - An answer to an earlier poll that arrives after a command's answer is dropped: the part shown
 *   never goes backwards.
 * - A key or Next item pressed while the last press is still waiting says so and is not lost
 *   silently. Safe scene whose answer carries no run still says the holding card is on screen.
 *
 * Screenshots land in test-results/proof/ (gitignored) as a side effect.
 */
import { expect, test, type Page } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const ROOT = resolve(__dirname, "../..");
const PROOF = "test-results/proof";
const PASSWORD = "fake-OBS-pass-stage_7Hw3";
const WIDTHS = [
  { name: "375", viewport: { width: 375, height: 812 } },
  { name: "1440", viewport: { width: 1440, height: 900 } },
];
// The show is on 6 December 2026, 7 pm to 8 pm, on the clock of the device that plans it.
const STARTS = "2026-12-06T19:00:00-06:00";
const ENDS = "2026-12-06T20:00:00-06:00";
const T0 = Date.parse(STARTS) / 1000;
const ANSWERS = { title: "chat with sparklehat", host: "Charlie", handle: "@sparklehat" };
const PARTS = [
  { id: "starting-soon", title: "Starting soon", scene: "Starting Soon", minutes: 5 },
  { id: "welcome", title: "Welcome", scene: "Host", minutes: 5 },
  { id: "scripture-clip", title: "Scripture and clip", scene: "Watch / Discuss", minutes: 10 },
  { id: "discuss", title: "Discuss with chat", scene: "Host", minutes: 15 },
  { id: "play", title: "Play", scene: "Gameplay", minutes: 18 },
  { id: "prayer", title: "Prayer", scene: "Host", minutes: 5 },
  { id: "closing", title: "Closing", scene: "Closing", minutes: 2 },
];
const SCENE_NAMES = ["Starting Soon", "Watch / Discuss", "Gameplay", "Screen Share", "Safe Scene", "LT:"];

test.use({ timezoneId: "America/Chicago", locale: "en-US" });

type Kit = {
  folder: string; origin: string; address: string; token: string;
  at: (seconds: number) => void;
  call: (method: string, path: string, body?: unknown) => Promise<{ status: number; data: any }>;
  obs: () => Promise<any>;
  plan: () => Promise<any>;
  graphic: (source: string) => string;
  stop: () => void;
};
const running: Kit[] = [];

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

/** A stand-in OBS and a remote pointed at it, each on a free port, with their own temporary files and a clock the test sets. */
async function startKit(options: { studio?: boolean; pages?: boolean } = {}): Promise<Kit> {
  const folder = mkdtempSync(join(tmpdir(), "kit-stage-"));
  // pages: a copy of the kit's pages, laid out as in the kit, so they can be opened from a file as OBS opens them.
  const media = join(folder, "obs/pages/media");
  if (options.pages) {
    cpSync(join(ROOT, "obs/pages"), join(folder, "obs/pages"), { recursive: true, filter: (from) => !from.startsWith(join(ROOT, "obs/pages/media")) });
    cpSync(join(ROOT, "kit.config.js"), join(folder, "kit.config.js"));
    mkdirSync(media, { recursive: true });
  }
  const clock = join(folder, "clock");
  const at = (seconds: number) => {
    // Written beside the file and moved into place, so the remote never reads it half written.
    writeFileSync(clock + ".next", String(T0 + seconds));
    renameSync(clock + ".next", clock);
  };
  at(-600);
  const obs = spawn("python3", ["tools/fake_obs.py", "--password", PASSWORD, ...(options.studio ? ["--studio"] : [])], { cwd: ROOT });
  const obsPort = Number((await said(obs, /listening on 127\.0\.0\.1:(\d+)/))[1]);
  expect(obsPort, "never the real OBS port").not.toBe(4455);
  writeFileSync(join(folder, "connection.js"), `window.KIT_CONNECTION = ${JSON.stringify({ port: obsPort, password: PASSWORD })};\n`);
  const remote = spawn("python3", ["tools/remote.py", "--port", "0", "--connection-file", join(folder, "connection.js"),
    "--token-file", join(folder, "remote.json"), "--clock-file", clock, ...(options.pages ? ["--server-file", join(media, "server.js")] : [])], { cwd: ROOT });
  const match = await said(remote, /(http:\/\/127\.0\.0\.1:(\d+))\/obs\/pages\/stage\.html#(\S+)/);
  expect(Number(match[2]), "never the owner's remote port").not.toBe(8770);
  const call = async (method: string, path: string, body?: unknown) => {
    const answer = await fetch(match[1] + path, {
      method, headers: { "X-Kit-Token": match[3], ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined,
    });
    return { status: answer.status, data: await answer.json() };
  };
  const kit: Kit = {
    folder, origin: match[1], address: match[0], token: match[3], at, call,
    obs: async () => (await call("GET", "/api/state")).data,
    // The Ministry stream plan from the answers, trimmed to fit the hour, saved as the page saves it.
    plan: async () => {
      const draft = await call("POST", "/api/plan", { show: { schemaVersion: 1, profile: ANSWERS, timing: { startsAt: STARTS, endsAt: ENDS } }, template: "ministry-stream" });
      draft.data.show.plan.find((part: any) => part.itemId === "play").durationSeconds = 18 * 60;
      expect((await call("PUT", "/api/show", draft.data.show)).status).toBe(200);
      return draft.data.show;
    },
    // The address the shipped scene collection gives one of its page sources, in the copy of the pages.
    graphic: (source) => {
      const shipped = JSON.parse(readFileSync(join(ROOT, "obs/scene-collection/exports/Streamer-Kit.collection.json"), "utf-8"));
      const found = shipped.sources.find((s: any) => s.name === source);
      return found.settings.url.replace("${KIT_URL}", pathToFileURL(folder).href);
    },
    stop: () => {
      obs.kill();
      remote.kill();
      rmSync(folder, { recursive: true, force: true });
    },
  };
  running.push(kit);
  return kit;
}

test.afterEach(() => {
  while (running.length) running.pop()!.stop();
});

/** Page errors, and every address the page asked for. */
function watch(page: Page) {
  const seen = { errors: [] as string[], asked: [] as string[] };
  page.on("pageerror", (error) => seen.errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") seen.errors.push(message.text());
  });
  page.on("request", (request) => seen.asked.push(request.url()));
  return seen;
}

const height = (page: Page, selector: string) => page.locator(selector).evaluate((el) => Math.round(el.getBoundingClientRect().height));
const colour = (page: Page, selector: string) => page.locator(selector).evaluate((el) => getComputedStyle(el).color);
const WARN = "rgb(245, 184, 61)";

/** Nothing wider than the window, nothing red, nothing that moves, and no control for a broadcast. */
async function follows(page: Page, width: number) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  const found = await page.evaluate(() => {
    const red = (value: string) => {
      const m = /rgba?\((\d+), (\d+), (\d+)/.exec(value);
      return !!m && +m[1] > 180 && +m[2] < 90 && +m[3] < 90;
    };
    const reds: string[] = [], moving: string[] = [];
    document.querySelectorAll<HTMLElement>("body *").forEach((el) => {
      const style = getComputedStyle(el);
      if ([style.color, style.backgroundColor, style.borderTopColor].some(red)) reds.push(el.id || el.className || el.tagName);
      if (style.animationName !== "none" || parseFloat(style.transitionDuration) > 0 || style.transform !== "none" || style.opacity !== "1") moving.push(el.id || el.className || el.tagName);
    });
    return { reds, moving, buttons: [...document.querySelectorAll("button")].map((b) => b.textContent || "") };
  });
  expect(found.reds, "red is kept for on air").toEqual([]);
  expect(found.moving, "nothing animates, moves or is translucent").toEqual([]);
  expect(found.buttons.filter((text) => /go live|end the show|(start|stop|end) (the )?(stream|broadcast)|record/i.test(text))).toEqual([]);
}

for (const size of WIDTHS) {
  test.describe(`at ${size.name} wide`, () => {
    test.use({ viewport: size.viewport });

    test("a show is planned from the four questions, with no address, file or OBS edited", async ({ page }) => {
      const kit = await startKit();
      const seen = watch(page);
      await page.goto(kit.address);
      // The pairing token is kept by the page and taken out of the address bar. With no show, the page opens on Plan.
      await expect(page).toHaveURL(kit.origin + "/obs/pages/stage.html");
      await expect(page.getByRole("tab", { name: "Plan" })).toHaveAttribute("aria-selected", "true");
      await expect(page.getByRole("tab")).toHaveText(["Status", "Worship", "Service", "Keys", "Presentations", "Presenter", "Plan", "Setup"]);

      // 1. Who is hosting?
      await expect(page.locator("#question")).toHaveText("Who is hosting?");
      await expect(page.locator("#step-label")).toHaveText("Question 1 of 4");
      await page.getByRole("button", { name: "Continue" }).click();
      await expect(page.locator("#plan-note")).toHaveText("Add your name.");
      await page.getByLabel("Your name").fill(ANSWERS.host);
      await page.getByLabel("Your channel's handle").fill(ANSWERS.handle);
      expect(await height(page, "#plan-next")).toBe(64);
      await page.getByRole("button", { name: "Continue" }).click();

      // 2. What is the show, and when?
      await expect(page.locator("#question")).toHaveText("What is the show, and when?");
      await page.getByLabel("The show's title").fill(ANSWERS.title);
      await page.getByLabel("Date").fill("2026-12-06");
      await page.getByLabel("Starts at").fill("19:00");
      await page.getByLabel("Must end by").fill("20:00");
      await page.getByRole("button", { name: "Continue" }).click();

      // 3. What kind of show is it?
      await expect(page.locator("#question")).toHaveText("What kind of show is it?");
      await expect(page.locator(".template h2")).toHaveText(["Ministry stream"]);
      await expect(page.locator(".template")).toContainText("7 parts, 62 min");
      await page.getByRole("button", { name: "Use Ministry stream" }).click();

      // 4. What happens, in order? Each part has its length and what viewers see, in plain words.
      await expect(page.locator("#question")).toHaveText("What happens, in order?");
      await expect(page.locator(".part-title")).toHaveText(PARTS.map((part) => part.title));
      await expect(page.locator(".pill")).toHaveText(["5 min", "5 min", "10 min", "15 min", "20 min", "5 min", "2 min"]);
      await expect(page.locator(".part .meta")).toHaveText([
        "Viewers see: the Starting soon card.", "Viewers see: you, full screen, with your name.", "Viewers see: the clip, you beside it, and the question.",
        "Viewers see: you, full screen, with the question.", "Viewers see: the game, with you in the corner.", "Viewers see: you, full screen, with the question.",
        "Viewers see: the Closing card.",
      ]);
      const text = await page.locator("#plan").innerText();
      expect(SCENE_NAMES.filter((name) => text.includes(name)), "no OBS scene name on the Plan tab").toEqual([]);

      // The parts are added up against the end time: 62 minutes in an hour, with an offer to shorten the longest part.
      await expect(page.locator("#sum-parts")).toHaveText("7 parts, 62 min");
      await expect(page.locator("#sum-end")).toHaveText("2 min past 8:00 pm");
      expect(await colour(page, "#sum-end")).toBe(WARN);
      await expect(page.locator("#offer-text")).toHaveText("The parts run 2 min past your end time.");
      await expect(page.getByRole("button", { name: "Shorten Play to 18 min" })).toBeVisible();
      await page.screenshot({ path: `${PROOF}/stage-plan-over-${size.name}.png`, fullPage: true });
      await page.getByRole("button", { name: "Shorten Play to 18 min" }).click();
      await expect(page.locator("#sum-end")).toHaveText("Ends at 8:00 pm");
      await expect(page.locator("#sum-parts")).toHaveText("7 parts, 60 min");
      await expect(page.locator("#offer")).toBeHidden();
      await expect(page.locator(".pill").nth(4)).toHaveText("18 min");

      // A part opens to its title, its length, its words, and its name on the board: 16 letters, counted.
      await page.getByRole("button", { name: "Scripture and clip" }).click();
      const board = page.getByLabel("Name on the board");
      await expect(board).toHaveValue("Scripture & clip");
      await expect(page.locator(".count")).toHaveText("16 of 16");
      await board.fill("");
      await board.pressSequentially("Scripture and a clip");
      await expect(board).toHaveValue("Scripture and a ");
      await expect(page.locator(".count")).toHaveText("16 of 16");
      await board.fill("Scripture");
      await expect(page.locator(".count")).toHaveText("9 of 16");
      await expect(page.getByLabel("Question", { exact: true })).toHaveValue("What stood out to you?");
      await page.getByLabel("Question", { exact: true }).fill("Where do you see yourself in this story?");
      await expect(page.getByLabel("Clip title")).toHaveValue(ANSWERS.title);
      // Lengthening a part puts the show over again, by exactly that much, and the offer comes back.
      await page.getByLabel("Length in minutes").fill("12");
      await expect(page.locator("#sum-end")).toHaveText("2 min past 8:00 pm");
      await expect(page.locator("#unsaved")).toHaveText("Changes are not saved yet.");
      await page.getByRole("button", { name: "Shorten Play to 16 min" }).click();
      await expect(page.locator("#sum-end")).toHaveText("Ends at 8:00 pm");
      await page.screenshot({ path: `${PROOF}/stage-plan-${size.name}.png`, fullPage: true });
      await follows(page, size.viewport.width);

      // Save writes the show file on the computer: the answers, the parts, and the OBS scene the app picked for each.
      await page.getByRole("button", { name: "Save the plan" }).click();
      await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");
      await expect(page.locator("#unsaved")).toHaveText("");
      const saved = JSON.parse(readFileSync(join(kit.folder, "show.json"), "utf-8"));
      expect(saved.profile).toEqual(ANSWERS);
      expect(saved.timing).toEqual({ startsAt: STARTS, endsAt: ENDS });
      expect(saved.plan.map((part: any) => [part.title, part.scene, part.durationSeconds])).toEqual([
        ["Starting soon", "Starting Soon", 300], ["Welcome", "Host", 300], ["Scripture and clip", "Watch / Discuss", 720], ["Discuss with chat", "Host", 900],
        ["Play", "Gameplay", 960], ["Prayer", "Host", 300], ["Closing", "Closing", 120],
      ]);
      expect(saved.plan[2].short).toBe("Scripture");
      expect(saved.plan[2].words["watch-discuss"].question).toBe("Where do you see yourself in this story?");
      expect(saved.plan[2].words["discussion-prompt"].question).toBe("Where do you see yourself in this story?");
      expect(saved.plan[0].words["starting-soon"]).toEqual({ eyebrow: "Starting soon", title: ANSWERS.title, note: "Charlie will be with you in a few minutes." });
      expect(saved.plan[1].words["lower-third"]).toEqual({ name: "Charlie", title: "@sparklehat" });
      expect(JSON.stringify(saved)).not.toMatch(/Your show|Your name|Host name|Your clip|yourchannel/);

      // Changing an answer afterwards carries into the words that were made from it.
      await page.locator('#steps [data-step="1"]').click();
      await page.getByLabel("Your name").fill("Tomi");
      await page.locator('#steps [data-step="4"]').click();
      await expect(page.locator("#question")).toHaveText("What happens, in order?");
      await page.getByRole("button", { name: "Save the plan" }).click();
      await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");
      const again = JSON.parse(readFileSync(join(kit.folder, "show.json"), "utf-8"));
      expect(again.plan[1].words["lower-third"].name).toBe("Tomi");
      expect(again.plan[2].words["watch-discuss"].question).toBe("Where do you see yourself in this story?");

      // The plan just saved is what Service runs.
      await page.getByRole("tab", { name: "Service" }).click();
      await expect(page.locator("#now-title")).toHaveText("Ready to start");
      await expect(page.locator("#list button")).toHaveCount(7);
      await expect(page.locator("#finish")).toHaveText("Finishing 8:00 pm, on time");

      expect(seen.errors).toEqual([]);
      expect(seen.asked.filter((address) => !address.startsWith(kit.origin + "/"))).toEqual([]);
      expect(seen.asked.filter((address) => /media|connection|controls/.test(address))).toEqual([]);
      expect(await page.content()).not.toContain(PASSWORD);
    });

    test("the whole show is run with Next item only, and the footer follows the clock", async ({ page }) => {
      const kit = await startKit();
      await kit.plan();
      const seen = watch(page);
      kit.at(-60);
      await page.goto(kit.address);
      // With a plan saved, the page opens on Service.
      await expect(page.getByRole("tab", { name: "Service" })).toHaveAttribute("aria-selected", "true");
      await expect(page.locator("#show")).toHaveText(ANSWERS.title);
      await expect(page.locator("#now-title")).toHaveText("Ready to start");
      await expect(page.locator("#say")).toHaveText("Next item puts Starting soon on screen.");
      await expect(page.locator("#ends-at")).toHaveText("Ends 8:00 pm");
      await expect(page.locator("#finish")).toHaveText("Finishing 8:00 pm, on time");
      await expect(page.locator("#back")).toBeDisabled();
      expect(await height(page, "#next-item")).toBe(64);
      expect(await height(page, "#back")).toBe(64);
      const next = page.getByRole("button", { name: "Next item" });

      // Each part runs a little long, as the mock's does: 5:02, then 6:26, then 7:14 into the third.
      const took = [302, 386, 434, 900, 1080, 300, 120];
      let now = 0;
      for (const [n, part] of PARTS.entries()) {
        kit.at(now);
        await next.click();
        await expect(page.locator("#now-title")).toHaveText(part.title);
        await expect(page.locator("#now-label")).toHaveText(`Now, part ${n + 1} of 7`);
        expect((await kit.obs()).live, `${part.title} is on air in OBS`).toBe(part.scene);
        await expect(page.locator("#next-title")).toHaveText(n < 6 ? PARTS[n + 1].title : "The end of the show");

        if (part.id === "welcome") {
          // The part's own overlay is switched on, and the six keys show it.
          expect((await kit.obs()).overlays["LT: Host"]).toBe(true);
          await expect(page.locator("#say")).toHaveText("Viewers see: you, full screen, with your name.");
          await expect(page.locator('#keys [data-key="h"]')).toHaveClass("on");
          await expect(page.locator('#keys [data-key="h"] .state')).toHaveText("Showing");
          await expect(page.locator("#list button").first().locator(".figure")).toHaveText("5:02 / 5:00");
        }
        if (part.id === "scripture-clip") {
          expect((await kit.obs()).overlays["LT: Host"]).toBe(false);
          kit.at(now + 434);
          await expect(page.locator("#time-used")).toHaveText("7:14 of 10:00");
          await expect(page.locator("#time-left")).toHaveText("2:46 left");
          await expect(page.locator("#clock")).toHaveText("18:42");
          await expect(page.locator("#say")).toHaveText("Viewers see: the clip, you beside it, and the question.");
          await expect(page.locator("#next-time")).toHaveText("15:00");
          await expect(page.locator("#parts-count")).toHaveText("Parts, 3 of 7");
          await expect(page.locator("#list .figure")).toHaveText(["5:02 / 5:00", "6:26 / 5:00", "7:14 / 10:00", "15:00", "18:00", "5:00", "2:00"]);
          await expect(page.locator("#list button.cur .name")).toHaveText("Now: Scripture and clip");
          // One definition of time: the planned end is the show's end time, and behind is the projected finish minus it.
          await expect(page.locator("#ends-at")).toHaveText("Ends 8:00 pm");
          await expect(page.locator("#finish")).toHaveText("Finishing 8:01 pm, 1:28 behind");
          expect(await colour(page, "#finish")).toBe(WARN);
          const body = await page.locator("#service").innerText();
          expect(SCENE_NAMES.filter((name) => body.includes(name)), "no OBS scene name on the Service tab").toEqual([]);
          await expect(page.locator("#keys button .name")).toHaveText(["Your name", "Question", "Run sheet", "Guest name", "Alert", "Mic"]);
          await follows(page, size.viewport.width);
          await page.screenshot({ path: `${PROOF}/stage-service-${size.name}.png`, fullPage: true });
        }
        now += took[n];
      }

      // Next item on the last part ends the show. The screen stays as it is.
      kit.at(now);
      await next.click();
      await expect(page.locator("#now-title")).toHaveText("The show is over");
      await expect(next).toBeDisabled();
      await expect(page.locator("#why")).toHaveText("The show is over. Back returns to the part it ended on.");
      expect((await kit.obs()).live).toBe("Closing");
      await expect(page.locator("#list .figure")).toHaveText(["5:02 / 5:00", "6:26 / 5:00", "7:14 / 10:00", "15:00 / 15:00", "18:00 / 18:00", "5:00 / 5:00", "2:00 / 2:00"]);
      await expect(page.locator("#time-used")).toHaveText("Ran 58:42");
      await expect(page.locator("#finish")).toHaveText("Finished 7:58 pm, 1:18 ahead");
      await page.screenshot({ path: `${PROOF}/stage-service-over-${size.name}.png`, fullPage: true });
      expect(seen.errors).toEqual([]);
      expect(seen.asked.filter((address) => !address.startsWith(kit.origin + "/"))).toEqual([]);
    });

    test("an over-time show: the part's time, the footer and Plan's offer all say so", async ({ page }) => {
      const kit = await startKit();
      await kit.plan();
      // The show starts five minutes late, and Welcome runs seven minutes past its five.
      kit.at(300);
      await page.goto(kit.address);
      await page.getByRole("button", { name: "Next item" }).click();
      await expect(page.locator("#now-title")).toHaveText("Starting soon");
      await expect(page.locator("#finish")).toHaveText("Finishing 8:05 pm, 5:00 behind");
      kit.at(600);
      await page.getByRole("button", { name: "Next item" }).click();
      await expect(page.locator("#now-title")).toHaveText("Welcome");
      kit.at(600 + 720);
      await expect(page.locator("#time-used")).toHaveText("12:00 of 5:00");
      await expect(page.locator("#time-left")).toHaveText("7:00 over");
      expect(await colour(page, "#time-left")).toBe(WARN);
      // Behind: now (7:22 pm) plus the parts still to come (50 min) is 8:12 pm, against an 8:00 pm end.
      await expect(page.locator("#ends-at")).toHaveText("Ends 8:00 pm");
      await expect(page.locator("#finish")).toHaveText("Finishing 8:12 pm, 12:00 behind");
      expect(await colour(page, "#finish")).toBe(WARN);
      await follows(page, size.viewport.width);
      await page.screenshot({ path: `${PROOF}/stage-over-time-${size.name}.png`, fullPage: true });

      // Plan uses the same end time. A part made longer than the hour allows brings the offer to shorten the longest.
      await page.getByRole("tab", { name: "Plan" }).click();
      await expect(page.locator("#sum-end")).toHaveText("Ends at 8:00 pm");
      await page.getByRole("button", { name: "Play" }).click();
      await page.getByLabel("Length in minutes").fill("30");
      await expect(page.locator("#sum-end")).toHaveText("12 min past 8:00 pm");
      await expect(page.getByRole("button", { name: "Shorten Play to 18 min" })).toBeVisible();
      await page.screenshot({ path: `${PROOF}/stage-over-time-plan-${size.name}.png`, fullPage: true });
    });

    test("Safe scene puts the holding card on air at once, and one button puts the part back", async ({ page }) => {
      const kit = await startKit();
      await kit.plan();
      kit.at(0);
      await page.goto(kit.address);
      await page.getByRole("button", { name: "Next item" }).click();
      kit.at(300);
      await page.getByRole("button", { name: "Next item" }).click();
      await expect(page.locator("#now-title")).toHaveText("Welcome");
      kit.at(420);
      await page.getByRole("button", { name: "Safe scene" }).click();
      await expect(page.locator("#aside")).toHaveText("The holding card is on screen now.");
      expect((await kit.obs()).live).toBe("Safe Scene");
      // The part and its clock go on: Safe scene covers the screen, it does not move the show.
      await expect(page.locator("#now-title")).toHaveText("Welcome");
      await expect(page.locator("#time-used")).toHaveText("2:00 of 5:00");
      await follows(page, size.viewport.width);
      await page.screenshot({ path: `${PROOF}/stage-safe-${size.name}.png`, fullPage: true });
      await page.getByRole("button", { name: "Put Welcome back on screen" }).click();
      await expect(page.locator("#aside")).toBeHidden();
      expect((await kit.obs()).live).toBe("Host");
      await expect(page.locator("#time-used")).toHaveText("2:00 of 5:00");

      // A part in the list can be gone to in two taps: the part, then the button that names it.
      await page.locator('#list [data-item="play"]').click();
      await page.getByRole("button", { name: "Go to Play" }).click();
      await expect(page.locator("#now-title")).toHaveText("Play");
      expect((await kit.obs()).live).toBe("Gameplay");
      await expect(page.locator("#list .figure").nth(2)).toHaveText("Skipped / 10:00");
      // Back returns to the part before.
      await page.getByRole("button", { name: "Back", exact: true }).click();
      await expect(page.locator("#now-title")).toHaveText("Discuss with chat");

      // The six keys: tapping one shows the graphic, tapping again hides it.
      const sheet = page.locator('#keys [data-key="r"]');
      await expect(sheet.locator(".state")).toHaveText("Hidden");
      await sheet.click();
      await expect(sheet.locator(".state")).toHaveText("Showing");
      expect((await kit.obs()).overlays["LT: Run sheet"]).toBe(true);
      await sheet.click();
      await expect(sheet.locator(".state")).toHaveText("Hidden");
      // No guest was planned, so the guest's key stays off: it has no name to show.
      const guest = page.locator('#keys [data-key="g"]');
      await expect(guest).toBeDisabled();
      await expect(guest.locator(".state")).toHaveText("Not planned");
      const mic = page.locator('#keys [data-key="m"]');
      await mic.click();
      await expect(mic.locator(".state")).toHaveText("Muted");
      await mic.click();
      await expect(mic.locator(".state")).toHaveText("On");

      // Starting again asks first, then clears the run and leaves the screen alone.
      await page.getByRole("button", { name: "Start again" }).click();
      await page.getByRole("button", { name: "Clear the run" }).click();
      await expect(page.locator("#now-title")).toHaveText("Ready to start");
      expect((await kit.obs()).live).toBe("Host");
    });

    test("a run left for hours asks whether to carry on or start over, and Safe scene still works", async ({ page }) => {
      const kit = await startKit();
      await kit.plan();
      const seen = watch(page);
      kit.at(0);
      await page.goto(kit.address);
      await page.getByRole("button", { name: "Next item" }).click();
      kit.at(300);
      await page.getByRole("button", { name: "Next item" }).click();
      await expect(page.locator("#now-title")).toHaveText("Welcome");
      const block = page.locator("#old");
      const carry = page.getByRole("button", { name: "Carry on from Welcome" });
      const over = page.getByRole("button", { name: "Start over" });
      // Welcome is 5 minutes long and started at 7:05 pm. Two hours past its length it is still an ordinary long part.
      kit.at(300 + 300 + 7200);
      await expect(page.locator("#time-left")).toHaveText("2:00:00 over");
      await expect(block).toBeHidden();
      await expect(page.getByRole("button", { name: "Next item" })).toBeEnabled();

      // The next evening the page is opened again. The run is still on Welcome.
      kit.at(300 + 86400);
      await expect(block).toBeVisible();
      await expect(block).toContainText("The run is still on Welcome. That part started on Sunday, December 6 at 7:05 pm.");
      await expect(page.locator("#next-item")).toBeHidden();
      await expect(page.locator("#back")).toBeHidden();
      await expect(page.locator("#next")).toBeHidden();
      await expect(page.locator("#return")).toBeHidden();
      await expect(carry).toBeVisible();
      await expect(over).toBeVisible();
      // None of the day-old figures is printed: no time over, no time behind, no running clock.
      await expect(page.locator("#time-used")).toHaveText("5:00 planned");
      await expect(page.locator("#time-left")).toHaveText("");
      await expect(page.locator("#clock")).toHaveText("");
      await expect(page.locator("#finish")).toHaveText("");
      await expect(page.locator('#list [data-item="welcome"] .figure')).toHaveText("5:00");
      await expect(page.locator("#service .now")).not.toContainText(/over|behind/);
      await expect(page.locator("#service .foot")).not.toContainText(/over|behind/);
      // The block's Start over is the one way to start over while it shows.
      await expect(page.getByRole("button", { name: "Start again" })).toBeHidden();
      expect(await height(page, "#carry-on")).toBe(64);
      expect(await height(page, "#start-over")).toBe(64);
      await expect(page.locator("#now-title")).toHaveText("Welcome");
      // A part in the list cannot be gone to either.
      await page.locator('#list [data-item="play"]').click();
      await expect(page.locator("#goto")).toBeHidden();
      await page.locator('#list [data-item="play"]').click();
      await page.reload();
      await expect(block).toBeVisible();
      await expect(carry).toBeVisible();
      await follows(page, size.viewport.width);
      await page.screenshot({ path: `${PROOF}/stage-old-run-${size.name}.png`, fullPage: true });

      // Safe scene is there and works. The keys work too.
      const safe = page.getByRole("button", { name: "Safe scene" });
      await expect(safe).toBeVisible();
      await expect(safe).toBeEnabled();
      expect((await kit.obs()).live).toBe("Host");
      await safe.click();
      await expect(page.locator("#aside")).toHaveText("The holding card is on screen now.");
      expect((await kit.obs()).live).toBe("Safe Scene");
      await expect(block).toBeVisible();
      const sheet = page.locator('#keys [data-key="r"]');
      await sheet.click();
      await expect(sheet.locator(".state")).toHaveText("Showing");
      await sheet.click();
      await expect(sheet.locator(".state")).toHaveText("Hidden");
      // Another device's Next item is refused while the run waits for an answer, and OBS is left alone.
      const refused = await kit.call("POST", "/api/rundown", { command: "rundown.next", itemId: "welcome" });
      expect(refused.status).toBe(409);
      expect(refused.data.error).toBe('The run has been on Welcome for hours, so that was not done. Press "Carry on from Welcome" or "Start over" first.');
      expect((await kit.obs()).live).toBe("Safe Scene");

      // Carry on: the same part, the same times, and Next item and Back are back. It does not ask again.
      await carry.click();
      await expect(block).toBeHidden();
      await expect(page.getByRole("button", { name: "Next item" })).toBeEnabled();
      await expect(page.getByRole("button", { name: "Back", exact: true })).toBeEnabled();
      await expect(page.locator("#now-title")).toHaveText("Welcome");
      await expect(page.locator("#time-used")).toHaveText("24:00:00 of 5:00");
      await expect(page.locator("#list .figure").first()).toHaveText("5:00 / 5:00");
      expect((await kit.obs()).live).toBe("Safe Scene");
      kit.at(300 + 2 * 86400);
      await expect(page.locator("#time-used")).toHaveText("48:00:00 of 5:00");
      await expect(block).toBeHidden();
      await page.getByRole("button", { name: "Put Welcome back on screen" }).click();
      expect((await kit.obs()).live).toBe("Host");
      await page.getByRole("button", { name: "Next item" }).click();
      await expect(page.locator("#now-title")).toHaveText("Scripture and clip");
      expect((await kit.obs()).live).toBe("Watch / Discuss");

      // That part is left for a day in its turn, and this time the show is started over.
      kit.at(300 + 3 * 86400);
      await expect(block).toContainText("The run is still on Scripture and clip. That part started on Tuesday, December 8 at 7:05 pm.");
      await page.getByRole("button", { name: "Carry on from Scripture and clip" }).waitFor();
      await over.click();
      await expect(block).toBeHidden();
      await expect(page.locator("#now-title")).toHaveText("Ready to start");
      await expect(page.locator("#next-title")).toHaveText("Starting soon");
      await expect(page.getByRole("button", { name: "Next item" })).toBeEnabled();
      expect((await kit.obs()).live).toBe("Watch / Discuss");
      expect((await kit.call("GET", "/api/rundown")).data.run).toEqual({ started: false, over: false, position: null, index: null, count: 7, old: null });
      expect(seen.errors).toEqual([]);
    });
  });
}

test.describe("at 390 wide", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("a part changed after a save is written by the next save", async ({ page }) => {
    const kit = await startKit();
    const seen = watch(page);
    const saved = () => JSON.parse(readFileSync(join(kit.folder, "show.json"), "utf-8")).plan;
    await page.goto(kit.address);
    await page.getByLabel("Your name").fill(ANSWERS.host);
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByLabel("The show's title").fill(ANSWERS.title);
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: "Use Ministry stream" }).click();

    const card = page.locator('.part[data-item="welcome"]');
    await card.locator(".part-head").click();
    await card.getByLabel("Length in minutes").fill("4");
    await expect(card.locator(".pill")).toHaveText("4 min");
    await page.getByRole("button", { name: "Save the plan" }).click();
    await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");
    expect([saved()[1].title, saved()[1].durationSeconds]).toEqual(["Welcome", 240]);

    // The editor is still open. Every field of it still changes the plan.
    await expect(card.getByLabel("Title")).toHaveValue("Welcome");
    await card.getByLabel("Title").fill("Welcome everyone");
    await card.getByLabel("Length in minutes").fill("3");
    await card.getByLabel("Name on the board").fill("Hello");
    await expect(page.locator("#unsaved")).toHaveText("Changes are not saved yet.");
    await expect(page.locator("#sum-parts")).toHaveText("7 parts, 60 min");
    await expect(card.locator(".part-title")).toHaveText("Welcome everyone");
    await expect(card.locator(".pill")).toHaveText("3 min");
    await page.getByRole("button", { name: "Save the plan" }).click();
    await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");
    await expect(page.locator("#unsaved")).toHaveText("");
    expect([saved()[1].title, saved()[1].durationSeconds, saved()[1].short]).toEqual(["Welcome everyone", 180, "Hello"]);
    await page.screenshot({ path: `${PROOF}/stage-plan-after-save-390.png`, fullPage: true });

    // Move down and Remove work on the saved plan too.
    await card.getByRole("button", { name: "Move down" }).click();
    await expect(page.locator(".part-title")).toHaveText(["Starting soon", "Scripture and clip", "Welcome everyone", "Discuss with chat", "Play", "Prayer", "Closing"]);
    await card.getByRole("button", { name: "Remove" }).click();
    await expect(page.locator(".part")).toHaveCount(6);
    await expect(page.locator("#sum-parts")).toHaveText("6 parts, 57 min");
    await page.getByRole("button", { name: "Save the plan" }).click();
    await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");
    expect(saved().map((part: any) => part.itemId)).toEqual(["starting-soon", "scripture-clip", "discuss", "play", "prayer", "closing"]);
    expect(seen.errors).toEqual([]);
  });

  test("the Run sheet key shows the plan with the current part marked, and the Guest name key shows the planned guest", async ({ page, context }) => {
    const kit = await startKit({ pages: true });
    const seen = watch(page);
    // Planned in the app: the answers, the template, and a guest's name on the Welcome part.
    await page.goto(kit.address);
    await page.getByLabel("Your name").fill(ANSWERS.host);
    await page.getByLabel("Your channel's handle").fill(ANSWERS.handle);
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByLabel("The show's title").fill(ANSWERS.title);
    await page.getByLabel("Date").fill("2026-12-06");
    await page.getByLabel("Starts at").fill("19:00");
    await page.getByLabel("Must end by").fill("20:10");
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: "Use Ministry stream" }).click();
    await page.locator('.part[data-item="welcome"] .part-head').click();
    await page.getByLabel("Guest's name, if you have one").fill("Jo Rivera");
    await page.screenshot({ path: `${PROOF}/stage-plan-guest-390.png`, fullPage: true });
    await page.getByRole("button", { name: "Save the plan" }).click();
    await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");

    // The three graphics, each opened from a file at the address the shipped scene collection gives it.
    const open = async (source: string) => {
      const graphic = await context.newPage();
      await graphic.setViewportSize({ width: 1920, height: 1080 });
      const errors: string[] = [];
      graphic.on("pageerror", (error) => errors.push(error.message));
      await graphic.goto(kit.graphic(source));
      return { graphic, errors };
    };
    const sheet = await open("LT: Run sheet page"), guest = await open("LT: Guest page"), host = await open("LT: Host page");
    const BOARD = ["Starting soon", "Welcome", "Scripture & clip", "Discuss", "Play", "Prayer", "Closing"];
    // Before the show starts the run sheet lists the plan, with no part marked.
    await expect(sheet.graphic.locator(".run__title")).toHaveText(BOARD);
    await expect(sheet.graphic.locator(".run__mark")).toHaveCount(0);

    // Run to the sixth part with Next item only.
    await page.getByRole("tab", { name: "Service" }).click();
    for (const [n, part] of PARTS.slice(0, 6).entries()) {
      kit.at(n * 60);
      await page.getByRole("button", { name: "Next item" }).click();
      await expect(page.locator("#now-title")).toHaveText(part.title);
    }
    await expect(sheet.graphic.locator(".run__title")).toHaveText(BOARD);
    await expect(sheet.graphic.locator('.run__row[aria-current="step"]')).toHaveText("06PrayerNow");
    await expect(sheet.graphic.locator(".run__mark")).toHaveText(["Now", "Next"]);
    await expect(sheet.graphic.locator(".run__row").nth(6)).toHaveText("07ClosingNext");
    const box = await sheet.graphic.locator(".run").boundingBox();
    expect(box!.y + box!.height, "seven parts fit on the 1080 screen").toBeLessThanOrEqual(1080);

    // The guest's graphic shows the guest, and the host's shows the host.
    await expect(guest.graphic.locator(".lt__name")).toHaveText("Jo Rivera");
    await expect(guest.graphic.locator(".lt")).not.toContainText(ANSWERS.host);
    await expect(guest.graphic.locator(".lt")).not.toContainText(ANSWERS.handle);
    await expect(host.graphic.locator(".lt__name")).toHaveText(ANSWERS.host);
    await expect(host.graphic.locator(".lt__title")).toHaveText(ANSWERS.handle);

    // Both keys work from the Service tab.
    const guestKey = page.locator('#keys [data-key="g"]'), sheetKey = page.locator('#keys [data-key="r"]');
    await expect(guestKey.locator(".state")).toHaveText("Hidden");
    await guestKey.click();
    await sheetKey.click();
    await expect(guestKey.locator(".state")).toHaveText("Showing");
    await expect(sheetKey.locator(".state")).toHaveText("Showing");
    expect((await kit.obs()).overlays).toMatchObject({ "LT: Guest": true, "LT: Run sheet": true });
    for (const shown of [sheet, guest]) {
      await shown.graphic.evaluate(() => document.fonts.ready);
      await shown.graphic.waitForTimeout(600); // the entrance has finished
    }
    await sheet.graphic.screenshot({ path: `${PROOF}/stage-run-sheet-graphic.png` });
    await guest.graphic.screenshot({ path: `${PROOF}/stage-guest-graphic.png` });
    await page.screenshot({ path: `${PROOF}/stage-service-keys-390.png`, fullPage: true });

    // The run sheet follows the show without being loaded again.
    kit.at(600);
    await page.getByRole("button", { name: "Next item" }).click();
    await expect(page.locator("#now-title")).toHaveText("Closing");
    await expect(sheet.graphic.locator('.run__row[aria-current="step"]')).toHaveText("07ClosingNow");
    await expect(sheet.graphic.locator(".run__mark")).toHaveText(["Now"]);
    expect(seen.errors).toEqual([]);
    expect([...sheet.errors, ...guest.errors, ...host.errors]).toEqual([]);
  });

  test("next week's show, planned over a show that was run, starts with Next item", async ({ page }) => {
    const kit = await startKit();
    const seen = watch(page);
    await kit.plan();
    await page.goto(kit.address);
    const next = page.getByRole("button", { name: "Next item" });
    // Week 1: the whole show, 7 minutes a part.
    for (const [n, part] of PARTS.entries()) {
      kit.at(n * 420);
      await next.click();
      await expect(page.locator("#now-title")).toHaveText(part.title);
    }
    kit.at(7 * 420);
    await next.click();
    await expect(page.locator("#now-title")).toHaveText("The show is over");
    await expect(next).toBeDisabled();

    // A week later, half an hour before the show: the same plan with next Sunday's date, saved from Plan.
    const week = 7 * 86400;
    kit.at(week - 1800);
    await page.reload();
    await page.getByRole("tab", { name: "Plan" }).click();
    await page.locator('#steps [data-step="2"]').click();
    await page.getByLabel("Date").fill("2026-12-13");
    await page.locator('#steps [data-step="4"]').click();
    await expect(page.locator("#question")).toHaveText("What happens, in order?");
    await page.getByRole("button", { name: "Save the plan" }).click();
    await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");

    // Service is on the new show, not on last week's run.
    await page.getByRole("tab", { name: "Service" }).click();
    await expect(page.locator("#now-label")).toHaveText("Not started");
    await expect(page.locator("#now-title")).toHaveText("Ready to start");
    await expect(page.locator("#next-title")).toHaveText("Starting soon");
    await expect(next).toBeEnabled();
    await expect(page.locator("#ends-at")).toHaveText("Ends 8:00 pm");
    await expect(page.locator("#finish")).toHaveText("Finishing 8:00 pm, on time");
    await expect(page.locator("#list .figure").first()).toHaveText("5:00");
    await expect(page.getByRole("button", { name: "Start again" })).toBeHidden();
    await page.screenshot({ path: `${PROOF}/stage-second-show-390.png`, fullPage: true });

    // And it is run with Next item and nothing else, on its own clock.
    let now = week;
    for (const [n, part] of PARTS.entries()) {
      kit.at(now);
      await next.click();
      await expect(page.locator("#now-title")).toHaveText(part.title);
      await expect(page.locator("#now-label")).toHaveText(`Now, part ${n + 1} of 7`);
      expect((await kit.obs()).live, `${part.title} is on air in OBS`).toBe(part.scene);
      now += part.minutes * 60;
    }
    await expect(page.locator("#finish")).toHaveText("Finishing 8:00 pm, on time");
    kit.at(now);
    await next.click();
    await expect(page.locator("#now-title")).toHaveText("The show is over");
    await expect(page.locator("#list .figure")).toHaveText(["5:00 / 5:00", "5:00 / 5:00", "10:00 / 10:00", "15:00 / 15:00", "18:00 / 18:00", "5:00 / 5:00", "2:00 / 2:00"]);
    await expect(page.locator("#finish")).toHaveText("Finished 8:00 pm, on time");
    expect(seen.errors).toEqual([]);
  });

  test("a part whose board name is emptied goes on the board by 16 letters of its title", async ({ page, context }) => {
    const kit = await startKit({ pages: true });
    const seen = watch(page);
    await answerQuestions(page, kit);
    // The template's own title here is 17 letters.
    await page.locator('.part[data-item="discuss"] .part-head').click();
    const board = page.getByLabel("Name on the board");
    await board.fill("");
    await expect(page.locator(".count")).toHaveText("0 of 16");
    await expect(board).toHaveAttribute("placeholder", "Discuss with cha");
    await page.locator('.part[data-item="prayer"] .part-head').click();
    await page.locator("[data-edit=title]").fill("Prayer requests from everyone in the chat tonight");
    await page.getByLabel("Name on the board").fill("");
    await expect(page.getByLabel("Name on the board")).toHaveAttribute("placeholder", "Prayer requests");
    await page.getByRole("button", { name: "Save the plan" }).click();
    await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");

    const graphic = await context.newPage();
    const errors = watch(graphic).errors;
    await graphic.setViewportSize({ width: 1920, height: 1080 });
    await graphic.goto(kit.graphic("LT: Run sheet page"));
    await expect(graphic.locator(".run__title")).toHaveText(["Starting soon", "Welcome", "Scripture & clip", "Discuss with cha", "Play", "Prayer requests", "Closing"]);
    for (const name of await graphic.locator(".run__title").allInnerTexts()) expect([...name].length, name).toBeLessThanOrEqual(16);
    expect([...seen.errors, ...errors]).toEqual([]);
  });

  test("a part added right after an edit, or edited while it is being added, is added with the edit kept", async ({ page }) => {
    const kit = await startKit();
    const seen = watch(page);
    await answerQuestions(page, kit);
    await page.locator("#add").click();
    await page.locator('.part[data-item="welcome"] .part-head').click();
    // The computer answers slowly, as it does to a phone on Wi-Fi.
    await page.route("**/api/plan", async (route) => {
      if (route.request().method() === "POST") await new Promise((done) => setTimeout(done, 400));
      await route.continue();
    });
    // One letter typed, and the kind chosen before the page has asked about the letter.
    await page.locator("[data-edit=title]").pressSequentially("!", { delay: 0 });
    await page.locator('#kinds [data-kind="break"]').click();
    await expect(page.locator(".part-title")).toHaveText(["Starting soon", "!Welcome", "Scripture and clip", "Discuss with chat", "Play", "Prayer", "Closing", "Take a break"]);
    await expect(page.locator("#kinds")).toBeHidden();
    await expect(page.locator("#plan-note")).toHaveText("");

    // The other way round: the kind chosen, and a letter typed while the computer is still answering.
    await page.locator('.part[data-item="closing"] .part-head').click();
    await page.locator("#add").click();
    await page.locator('#kinds [data-kind="break"]').click();
    await page.locator("[data-edit=title]").pressSequentially("?", { delay: 0 });
    await expect(page.locator(".part-title")).toHaveText(["Starting soon", "!Welcome", "Scripture and clip", "Discuss with chat", "Play", "Prayer", "?Closing", "Take a break", "Take a break"]);
    await expect(page.locator("#kinds")).toBeHidden();

    await page.unroute("**/api/plan");
    await page.getByRole("button", { name: "Save the plan" }).click();
    await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");
    const saved = JSON.parse(readFileSync(join(kit.folder, "show.json"), "utf-8")).plan;
    expect(saved.map((part: any) => part.title)).toEqual(["Starting soon", "!Welcome", "Scripture and clip", "Discuss with chat", "Play", "Prayer", "?Closing", "Take a break", "Take a break"]);
    expect(seen.errors).toEqual([]);
  });
  test("Remove and Move down change the list at once, a double tap counts once, and only the open part is removed", async ({ page }) => {
    const kit = await startKit();
    const seen = watch(page);
    await kit.plan();
    await page.goto(kit.address);
    await page.getByRole("tab", { name: "Plan" }).click();
    await expect(page.locator(".part-title")).toHaveText(PARTS.map((part) => part.title));

    // Another part has no title, so the computer refuses to check the plan.
    const first = page.locator('.part[data-item="starting-soon"]');
    await first.locator(".part-head").click();
    await first.getByLabel("Title", { exact: true }).fill("");
    await expect(page.locator("#plan-note")).toHaveText("Part 1 needs a title.");
    await page.locator('.part[data-item="play"] .part-head').click();
    await page.locator('.part[data-item="play"]').getByRole("button", { name: "Remove" }).click();
    // Play is gone from the screen though the plan was refused, so there is no Remove to press a second time.
    await expect(page.locator(".part-title")).toHaveText(["", "Welcome", "Scripture and clip", "Discuss with chat", "Prayer", "Closing"]);
    await expect(page.locator("#plan-note")).toHaveText("Part 1 needs a title.");
    await expect(page.locator("#sum-parts")).toHaveText("6 parts, 42 min");
    await expect(page.locator("#sum-end")).toHaveText("Not checked against the end time yet");
    await expect(page.getByRole("button", { name: "Remove" })).toHaveCount(0);
    await first.locator(".part-head").click();
    await first.getByLabel("Title", { exact: true }).fill("Starting soon");
    await expect(page.locator("#sum-end")).toHaveText("Ends 7:42 pm, 18 min to spare");
    await page.screenshot({ path: `${PROOF}/stage-plan-remove-390.png`, fullPage: true });

    // The computer answers slowly, as it does to a phone on Wi-Fi, and each button is tapped twice.
    await page.route("**/api/plan", async (route) => {
      if (route.request().method() === "POST") await new Promise((done) => setTimeout(done, 400));
      await route.continue();
    });
    await page.locator('.part[data-item="discuss"] .part-head').click();
    await page.locator('.part[data-item="discuss"]').getByRole("button", { name: "Remove" }).dblclick();
    await expect(page.locator(".part-title")).toHaveText(["Starting soon", "Welcome", "Scripture and clip", "Prayer", "Closing"]);
    await page.locator('.part[data-item="welcome"] .part-head').click();
    await page.locator('.part[data-item="welcome"]').getByRole("button", { name: "Move down" }).dblclick();
    await expect(page.locator(".part-title")).toHaveText(["Starting soon", "Scripture and clip", "Welcome", "Prayer", "Closing"]);
    await expect(page.locator("#sum-parts")).toHaveText("5 parts, 27 min");
    // Nothing more happens once the answers are in.
    await page.waitForTimeout(1500);
    await expect(page.locator(".part-title")).toHaveText(["Starting soon", "Scripture and clip", "Welcome", "Prayer", "Closing"]);

    await page.unroute("**/api/plan");
    await page.getByRole("button", { name: "Save the plan" }).click();
    await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");
    const saved = JSON.parse(readFileSync(join(kit.folder, "show.json"), "utf-8")).plan;
    expect(saved.map((part: any) => part.itemId)).toEqual(["starting-soon", "scripture-clip", "welcome", "prayer", "closing"]);
    // The only errors are the browser's own lines for the plan the computer refused while the title was empty.
    expect(seen.errors.filter((line) => !line.includes("status of 400"))).toEqual([]);
  });
});

/** The first three questions answered, and the Ministry stream template used: the page is on the parts. */
async function answerQuestions(page: Page, kit: Kit) {
  await page.goto(kit.address);
  await page.getByLabel("Your name").fill(ANSWERS.host);
  await page.getByLabel("Your channel's handle").fill(ANSWERS.handle);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("The show's title").fill(ANSWERS.title);
  await page.getByLabel("Date").fill("2026-12-06");
  await page.getByLabel("Starts at").fill("19:00");
  await page.getByLabel("Must end by").fill("20:10");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Use Ministry stream" }).click();
  await expect(page.locator("#question")).toHaveText("What happens, in order?");
}

test.describe("on a phone", () => {
  test.use({ viewport: WIDTHS[0].viewport });

  test("a page that has fallen behind cannot move the show a second time", async ({ page }) => {
    const kit = await startKit();
    await kit.plan();
    kit.at(0);
    await page.goto(kit.address);
    await page.getByRole("button", { name: "Next item" }).click();
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    // The page stops hearing from the computer, and another device moves the show on to Welcome.
    await page.route("**/api/rundown", (route) => (route.request().method() === "GET" ? route.abort() : route.continue()));
    expect((await kit.call("POST", "/api/rundown", { command: "rundown.next", itemId: "starting-soon" })).status).toBe(200);
    expect((await kit.obs()).live).toBe("Host");
    // This page still shows Starting soon. Its Next item would have gone to Welcome; it must not go past it.
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    await page.getByRole("button", { name: "Next item" }).click();
    await expect(page.locator("#service-note")).toHaveText("The show had already moved, so that was not done. Look at the part it is on and press again.");
    expect((await kit.obs()).live).toBe("Host");
    expect((await kit.call("GET", "/api/rundown")).data.current.itemId).toBe("welcome");
    await page.unroute("**/api/rundown");
    await expect(page.locator("#now-title")).toHaveText("Welcome");
  });

  test("Safe scene works from a page that is behind another device, and from one last told OBS was not connected", async ({ page }) => {
    const kit = await startKit();
    await kit.plan();
    kit.at(0);
    await page.goto(kit.address);
    await page.getByRole("button", { name: "Next item" }).click();
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    // The page stops hearing from the computer. The last thing it is told is that OBS is not connected.
    let down = true;
    await page.route("**/api/rundown", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      if (!down) return route.abort();
      const answer = await route.fetch();
      const view = await answer.json();
      await route.fulfill({ response: answer, json: { ...view, obs: { connected: false, reason: "down" }, screen: { safe: false } } });
    });
    await expect(page.locator("#status")).toContainText("Not connected to OBS.");
    down = false;
    // Another device moves the show on to Welcome. This page still shows Starting soon.
    expect((await kit.call("POST", "/api/rundown", { command: "rundown.next", itemId: "starting-soon" })).status).toBe(200);
    expect((await kit.obs()).live).toBe("Host");
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    const safe = page.getByRole("button", { name: "Safe scene" });
    await expect(safe).toBeEnabled();
    await safe.click();
    await expect(page.locator("#aside")).toHaveText("The holding card is on screen now.");
    expect((await kit.obs()).live).toBe("Safe Scene");
    // The answer brought the page up to date, and the show did not move.
    await expect(page.locator("#now-title")).toHaveText("Welcome");
    expect((await kit.call("GET", "/api/rundown")).data.current.itemId).toBe("welcome");
    await safe.click();
    await expect(page.locator("#aside")).toHaveText("The holding card is on screen now.");
    expect((await kit.obs()).live).toBe("Safe Scene");
  });

  test("a show saved from Plan in the middle of its run with a new start time stays on its part", async ({ page }) => {
    const kit = await startKit();
    const seen = watch(page);
    await kit.plan();
    kit.at(0);
    await page.goto(kit.address);
    const next = page.getByRole("button", { name: "Next item" });
    await next.click();
    kit.at(300);
    await next.click();
    await expect(page.locator("#now-title")).toHaveText("Welcome");
    kit.at(400);
    // In Plan, the start is moved five minutes later and the plan is saved.
    await page.getByRole("tab", { name: "Plan" }).click();
    await page.locator('#steps [data-step="2"]').click();
    await page.getByLabel("Starts at").fill("19:05");
    await page.locator('#steps [data-step="4"]').click();
    await expect(page.locator("#question")).toHaveText("What happens, in order?");
    await page.getByRole("button", { name: "Save the plan" }).click();
    await expect(page.locator("#plan-note")).toHaveText("Saved. Open Service to run it.");
    expect((await kit.call("GET", "/api/show")).data.show.timing.startsAt).toBe("2026-12-06T19:05:00-06:00");
    // Service is still on Welcome with its times, and Next item goes to the part after it.
    await page.getByRole("tab", { name: "Service" }).click();
    await expect(page.locator("#now-title")).toHaveText("Welcome");
    await expect(page.locator("#now-label")).toHaveText("Now, part 2 of 7");
    await expect(page.locator("#time-used")).toHaveText("1:40 of 5:00");
    await expect(page.locator("#list .figure").first()).toHaveText("5:00 / 5:00");
    await page.screenshot({ path: `${PROOF}/stage-saved-mid-show-390.png`, fullPage: true });
    await next.click();
    await expect(page.locator("#now-title")).toHaveText("Scripture and clip");
    expect((await kit.obs()).live).toBe("Watch / Discuss");

    // Moving the show to another day leaves that run behind, and the save says so.
    await page.getByRole("tab", { name: "Plan" }).click();
    await page.locator('#steps [data-step="2"]').click();
    await page.getByLabel("Date").fill("2026-12-13");
    await page.locator('#steps [data-step="4"]').click();
    await page.getByRole("button", { name: "Save the plan" }).click();
    await expect(page.locator("#plan-note")).toHaveText("Saved. The show is now on another day, so the run you were in the middle of is not used for it. Service starts from the first part.");
    await page.getByRole("tab", { name: "Service" }).click();
    await expect(page.locator("#now-title")).toHaveText("Ready to start");
    expect(seen.errors).toEqual([]);
  });

  test("an answer to an earlier poll that arrives after Next item's answer does not put the earlier part back", async ({ page }) => {
    const kit = await startKit();
    await kit.plan();
    kit.at(0);
    await page.goto(kit.address);
    const next = page.getByRole("button", { name: "Next item" });
    await next.click();
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    // The next poll is answered by the computer at once and held on its way back to the page.
    let hold = true;
    let held = 0;
    let release = () => {};
    const released = new Promise<void>((done) => (release = done));
    await page.route("**/api/rundown", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      if (!hold) return route.abort();   // later polls are lost, so nothing mends a wrong redraw
      hold = false;
      const answer = await route.fetch();
      const body = await answer.text();
      expect(JSON.parse(body).current.itemId).toBe("starting-soon");
      held++;
      await released;
      await route.fulfill({ response: answer, body });
    });
    await expect.poll(() => held).toBe(1);
    // Next item is pressed and answered while that poll is still on its way.
    kit.at(300);
    await next.click();
    await expect(page.locator("#now-title")).toHaveText("Welcome");
    const titles = page.evaluate(() => new Promise<string[]>((done) => {
      const seen: string[] = [], title = document.getElementById("now-title")!;
      new MutationObserver(() => seen.push(title.textContent || "")).observe(title, { childList: true, characterData: true, subtree: true });
      setTimeout(() => done(seen), 1500);
    }));
    release();
    expect((await titles).filter((title) => title !== "Welcome"), "the part shown never goes backwards").toEqual([]);
    await expect(page.locator("#now-title")).toHaveText("Welcome");
    await page.unroute("**/api/rundown");
    await expect(page.locator("#time-used")).toHaveText("0:00 of 5:00");
  });

  test("a key or Next item pressed while the last press is waiting says so, and Safe scene copes with an answer that has no run", async ({ page }) => {
    const kit = await startKit();
    const seen = watch(page);
    await kit.plan();
    kit.at(0);
    await page.goto(kit.address);
    const next = page.getByRole("button", { name: "Next item" });
    await next.click();
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    const sheet = page.locator('#keys [data-key="r"]');
    await expect(sheet.locator(".state")).toHaveText("Hidden");

    // Next item is slow to be answered. A key pressed meanwhile is not done, and the page says so.
    let letGo = () => {};
    let waiting = new Promise<void>((done) => (letGo = done));
    await page.route("**/api/rundown", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      await waiting;
      await route.continue();
    });
    kit.at(300);
    await next.click();
    await sheet.click();
    await expect(page.locator("#service-note")).toHaveText("Still doing the last press. Press again when it is done.");
    expect((await kit.obs()).overlays["LT: Run sheet"]).toBe(false);
    letGo();
    await expect(page.locator("#now-title")).toHaveText("Welcome");
    await page.unroute("**/api/rundown");
    await sheet.click();
    await expect(sheet.locator(".state")).toHaveText("Showing");

    // A key is slow to be answered. Next item pressed meanwhile is not done, and the page says so.
    waiting = new Promise<void>((done) => (letGo = done));
    await page.route("**/api/press", async (route) => {
      await waiting;
      await route.continue();
    });
    await sheet.click();
    await next.click();
    await expect(page.locator("#service-note")).toHaveText("Still doing the last press. Press again when it is done.");
    expect((await kit.call("GET", "/api/rundown")).data.current.itemId).toBe("welcome");
    letGo();
    await expect(sheet.locator(".state")).toHaveText("Hidden");
    await page.unroute("**/api/press");

    // Safe scene answered with ok and no run (the computer could not draw it): the page says what happened.
    await page.route("**/api/safe", async (route) => {
      const answer = await route.fetch();
      await route.fulfill({ response: answer, json: { ok: true } });
    });
    await page.getByRole("button", { name: "Safe scene" }).click();
    await expect(page.locator("#service-note")).toHaveText("The holding card is on screen.");
    expect((await kit.obs()).live).toBe("Safe Scene");
    await expect(page.locator("#aside")).toHaveText("The holding card is on screen now.");
    expect(seen.errors).toEqual([]);
  });

  test("with Studio Mode on, Next item puts the part on air at once with its graphics, and there is no Take", async ({ page }) => {
    const kit = await startKit({ studio: true });
    await kit.plan();
    kit.at(0);
    await page.goto(kit.address);
    await expect(page.locator("#say")).toHaveText("Next item puts Starting soon on screen.");
    await expect(page.getByRole("button", { name: "Take" })).toHaveCount(0);
    const before = await kit.obs();
    expect(before.studio).toBe(true);
    await page.getByRole("button", { name: "Next item" }).click();
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    kit.at(300);
    await page.getByRole("button", { name: "Next item" }).click();
    await expect(page.locator("#now-title")).toHaveText("Welcome");
    // Welcome is on air, with the host's name, in that one press. Preview is as it was.
    let obs = await kit.obs();
    expect([obs.live, obs.preview]).toEqual(["Host", before.preview]);
    expect(obs.overlays["LT: Host"]).toBe(true);
    await expect(page.locator("#aside")).toBeHidden();
    await expect(page.locator("#service")).not.toContainText(/Preview|Take\b/);
    await page.screenshot({ path: `${PROOF}/stage-studio-375.png`, fullPage: true });
    // The part after it takes the name off as its own scene goes on air, not before.
    kit.at(600);
    await page.getByRole("button", { name: "Next item" }).click();
    await expect(page.locator("#now-title")).toHaveText("Scripture and clip");
    obs = await kit.obs();
    expect([obs.live, obs.preview, obs.overlays["LT: Host"]]).toEqual(["Watch / Discuss", before.preview, false]);
    await page.getByRole("button", { name: "Back", exact: true }).click();
    await expect(page.locator("#now-title")).toHaveText("Welcome");
    expect((await kit.obs()).live).toBe("Host");

    // Safe scene, then its way back: one press puts the part on air again.
    await page.getByRole("button", { name: "Safe scene" }).click();
    await expect(page.locator("#aside")).toHaveText("The holding card is on screen now.");
    expect((await kit.obs()).live).toBe("Safe Scene");
    await page.getByRole("button", { name: "Put Welcome back on screen" }).click();
    await expect(page.locator("#aside")).toBeHidden();
    await expect(page.getByRole("button", { name: "Put Welcome back on screen" })).toBeHidden();
    expect((await kit.obs()).live).toBe("Host");
    await expect(page.locator("#now-title")).toHaveText("Welcome");
  });

  test("when the computer cannot work out where the run is, the page says so and Start again still clears the run", async ({ page }) => {
    const kit = await startKit();
    const seen = watch(page);
    await kit.plan();
    kit.at(0);
    await page.goto(kit.address);
    const next = page.getByRole("button", { name: "Next item" });
    await next.click();
    kit.at(300);
    await next.click();
    await expect(page.locator("#now-title")).toHaveText("Welcome");
    // From here the computer answers every look at the run with an error, as it does when the run cannot be drawn.
    const lost = { error: "The computer could not work out where the run is. Press Start again to clear the run.", itemId: "welcome" };
    await page.route("**/api/rundown", async (route) => {
      if (route.request().method() === "GET") return route.fulfill({ status: 500, json: lost });
      const answer = await route.fetch();
      await route.fulfill({ response: answer, json: { ok: true, notes: [] } });   // the command is done, and its answer has no run either
    });
    await page.reload();
    await page.getByRole("tab", { name: "Service" }).click();
    await expect(page.locator("#status")).toHaveText(lost.error);
    await expect(next).toBeDisabled();
    const again = page.getByRole("button", { name: "Start again" });
    await expect(again).toBeVisible();
    await again.click();
    await page.getByRole("button", { name: "Clear the run" }).click();
    await expect.poll(async () => (await kit.call("GET", "/api/rundown")).data.run.started).toBe(false);
    await page.unroute("**/api/rundown");
    await expect(page.locator("#now-title")).toHaveText("Ready to start");
    await expect(page.locator("#status")).toBeHidden();
    await expect(next).toBeEnabled();
    expect(seen.errors.filter((text) => !/500/.test(text))).toEqual([]);
  });

  test("the run sheet graphic keeps Now and the part after it on the page when the plan is longer than the page", async ({ context }) => {
    const kit = await startKit({ pages: true });
    const show = await kit.plan();
    // Fourteen parts: the seven of the template and seven more.
    for (let n = 8; n <= 14; n++) show.plan.push({ itemId: `extra-${n}`, title: `Extra part ${n}`, kind: "talk", durationSeconds: 60, scene: "Host", short: `Extra ${n}` });
    expect((await kit.call("PUT", "/api/show", show)).status).toBe(200);
    const graphic = await context.newPage();
    await graphic.setViewportSize({ width: 1920, height: 1080 });
    const errors: string[] = [];
    graphic.on("pageerror", (error) => errors.push(error.message));
    await graphic.goto(kit.graphic("LT: Run sheet page"));
    const rows = graphic.locator(".run__row");
    const inside = async (row: ReturnType<typeof rows.nth>) => {
      const box = (await row.boundingBox())!;
      return box.y >= 0 && box.y + box.height <= 1080;
    };
    const numbers = () => graphic.locator(".run__num").allTextContents();
    // Before the run: the rows that fit, from the first, all of them on the page.
    await expect(rows.first()).toBeVisible();
    const fits = await rows.count();
    expect(fits).toBeGreaterThanOrEqual(5);
    expect(fits).toBeLessThan(14);
    expect(await numbers()).toEqual(Array.from({ length: fits }, (_, n) => String(n + 1).padStart(2, "0")));
    expect(await inside(rows.last())).toBe(true);

    // On the first part: Now is row 1, Next is row 2.
    kit.at(0);
    expect((await kit.call("POST", "/api/rundown", { command: "rundown.next", itemId: null })).status).toBe(200);
    await expect(graphic.locator('.run__row[aria-current="step"] .run__num')).toHaveText("01");
    expect((await numbers())[0]).toBe("01");
    // In the middle: Now and Next are both on the page, in order, with the parts around them.
    expect((await kit.call("POST", "/api/rundown", { command: "rundown.jump", itemId: "starting-soon", to: "extra-9" })).status).toBe(200);
    const now = graphic.locator('.run__row[aria-current="step"]');
    await expect(now.locator(".run__num")).toHaveText("09");
    await expect(now.locator(".run__mark")).toHaveText("Now");
    expect(await rows.count()).toBe(fits);
    expect(await inside(now)).toBe(true);
    const next = graphic.locator(".run__row", { has: graphic.locator(".run__mark", { hasText: "Next" }) });
    await expect(next.locator(".run__num")).toHaveText("10");
    expect(await inside(next)).toBe(true);
    const shown = (await numbers()).map(Number);
    expect(shown).toEqual(Array.from({ length: fits }, (_, n) => shown[0] + n));
    // On the last part: Now is the last row and is whole.
    expect((await kit.call("POST", "/api/rundown", { command: "rundown.jump", itemId: "extra-9", to: "extra-14" })).status).toBe(200);
    await expect(now.locator(".run__num")).toHaveText("14");
    await expect(now.locator(".run__title")).toHaveText("Extra 14");
    expect(await inside(now)).toBe(true);
    expect(await rows.count()).toBe(fits);
    expect((await numbers()).map(Number)).toEqual(Array.from({ length: fits }, (_, n) => 14 - fits + 1 + n));
    await graphic.screenshot({ path: `${PROOF}/stage-run-sheet-long.png` });
    expect(errors).toEqual([]);
  });

  test("the run sheet graphic keeps Now on the page when some names take two lines", async ({ context }) => {
    const kit = await startKit({ pages: true });
    // No show is saved, so the page takes its parts from its address, as the README documents: ?items=...&current=...
    const long = "A name long enough to take two lines on the board";
    const items = ["Welcome", "Watch", long, long, long, long, long, long, "Discuss", "Play", "Pray", long];
    const graphic = await context.newPage();
    await graphic.setViewportSize({ width: 1920, height: 1080 });
    const address = (current: number, list = items) => pathToFileURL(join(kit.folder, "obs/pages/run-sheet.html")).href + "?items=" + encodeURIComponent(list.join("|")) + "&current=" + current;
    const now = graphic.locator('.run__row[aria-current="step"]');
    const whole = async (row: typeof now) => {
      const box = (await row.boundingBox())!;
      return box.y >= 0 && box.y + box.height <= 1080;
    };
    const heights = async () => graphic.locator(".run__row").evaluateAll((rows) => rows.map((row) => Math.round(row.getBoundingClientRect().height)));
    // Now on the last row, which takes two lines itself.
    await graphic.goto(address(12));
    await expect(now.locator(".run__num")).toHaveText("12");
    expect(new Set(await heights()).size, "the rows are of more than one height").toBeGreaterThan(1);
    expect(await whole(now)).toBe(true);
    const panel = (await graphic.locator(".run").boundingBox())!;
    expect(panel.y + panel.height).toBeLessThanOrEqual(1080);
    const shown = (await graphic.locator(".run__num").allTextContents()).map(Number);
    expect(shown[shown.length - 1]).toBe(12);
    expect(shown).toEqual(Array.from({ length: shown.length }, (_, n) => shown[0] + n));
    expect(shown.length).toBeGreaterThanOrEqual(4);
    await graphic.screenshot({ path: `${PROOF}/stage-run-sheet-wrapped.png` });
    // Now in the middle: it and the part after it are whole, and so is the panel.
    await graphic.goto(address(7));
    await expect(now.locator(".run__num")).toHaveText("07");
    expect(await whole(now)).toBe(true);
    const next = graphic.locator(".run__row", { has: graphic.locator(".run__mark", { hasText: "Next" }) });
    await expect(next.locator(".run__num")).toHaveText("08");
    expect(await whole(next)).toBe(true);
    const middle = (await graphic.locator(".run").boundingBox())!;
    expect(middle.y + middle.height).toBeLessThanOrEqual(1080);
    // The first name takes two lines and the other nineteen take one, with Now on the last.
    await graphic.goto(address(20, [long, ...Array.from({ length: 19 }, (_, n) => `Part ${n + 2}`)]));
    await expect(now.locator(".run__num")).toHaveText("20");
    expect(await whole(now), "the Now row is whole when the first row is the tall one").toBe(true);
    const tail = (await graphic.locator(".run").boundingBox())!;
    expect(tail.y + tail.height).toBeLessThanOrEqual(1080);
    expect((await graphic.locator(".run__num").allTextContents()).length).toBeGreaterThanOrEqual(8);
  });

  test("the offer to shorten the longest part goes away as soon as the draft changes, and a stale one cannot be taken", async ({ page }) => {
    const kit = await startKit();
    const show = await kit.plan();
    show.plan.find((part: any) => part.itemId === "play").durationSeconds = 20 * 60;   // 62 minutes in the hour: 2 minutes over
    expect((await kit.call("PUT", "/api/show", show)).status).toBe(200);
    await page.goto(kit.address);
    await page.getByRole("tab", { name: "Plan" }).click();
    await expect(page.locator("#offer-take")).toHaveText("Shorten Play to 18 min");
    // The computer is slow to check the next change.
    let letGo = () => {};
    const waiting = new Promise<void>((done) => (letGo = done));
    await page.route("**/api/plan", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      await waiting;
      await route.continue();
    });
    // Discuss with chat is made 30 minutes long: now it is the longest, and the show is 17 minutes over.
    await page.locator('.part[data-item="discuss"] .part-head').click();
    await page.locator('.part[data-item="discuss"] [data-edit="minutes"]').fill("30");
    await expect(page.locator("#offer")).toBeHidden();
    // Even if the old offer's button is pressed by a script, nothing is shortened from the old sum.
    await page.locator("#offer-take").evaluate((button: HTMLButtonElement) => button.click());
    await expect(page.locator('.part[data-item="play"] .pill')).toHaveText("20 min");
    letGo();
    await expect(page.locator("#offer-take")).toHaveText("Shorten Discuss with chat to 13 min");
    await expect(page.locator('.part[data-item="play"] .pill')).toHaveText("20 min");
    await page.unroute("**/api/plan");
    await page.locator("#offer-take").click();
    await expect(page.locator('.part[data-item="discuss"] .pill')).toHaveText("13 min");
    await expect(page.locator("#offer")).toBeHidden();
    await expect(page.locator("#sum-end")).toHaveText("Ends at 8:00 pm");
  });

  test("a device without the pairing token is asked to pair and gets no plan and no controls", async ({ page }) => {
    const kit = await startKit();
    await kit.plan();
    await page.goto(kit.origin + "/obs/pages/stage.html");
    await expect(page.getByRole("heading", { name: "Pair this device" })).toBeVisible();
    await expect(page.locator("#plan")).toBeHidden();
    await expect(page.locator("#service")).toBeHidden();
    await expect(page.locator("#keys button")).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText(ANSWERS.title);
    // Opening the pairing address in the same tab pairs it.
    await page.goto(kit.address);
    await expect(page.locator("#now-title")).toHaveText("Ready to start");
    expect(await page.evaluate(() => localStorage.getItem("kit-remote:token"))).toBe(kit.token);
  });

  test("the page works at the width of a narrow OBS dock", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 700 });
    const kit = await startKit();
    await kit.plan();
    kit.at(0);
    await page.goto(kit.address);
    await page.getByRole("button", { name: "Next item" }).click();
    await expect(page.locator("#now-title")).toHaveText("Starting soon");
    await follows(page, 320);
    await page.getByRole("tab", { name: "Plan" }).click();
    await expect(page.locator(".part-title")).toHaveCount(7);
    await follows(page, 320);
    await page.screenshot({ path: `${PROOF}/stage-dock-320.png`, fullPage: true });
  });
});
