import { readFile } from "node:fs/promises";
import { test, expect } from "@playwright/test";

// Four seconds of silent PCM. Browser tests never send sound to a device.
function wav(name: string, seconds = 4) {
  const size = 16000 * seconds;
  const buffer = Buffer.alloc(44 + size);
  buffer.write("RIFF");
  buffer.writeUInt32LE(size + 36, 4);
  buffer.write("WAVEfmt ", 8);
  buffer.writeUInt32LE(16, 16);
  buffer.writeUInt16LE(1, 20);
  buffer.writeUInt16LE(1, 22);
  buffer.writeUInt32LE(8000, 24);
  buffer.writeUInt32LE(16000, 28);
  buffer.writeUInt16LE(2, 32);
  buffer.writeUInt16LE(16, 34);
  buffer.write("data", 36);
  buffer.writeUInt32LE(size, 40);
  return { name, mimeType: "audio/wav", buffer };
}

const items = [
  { id: "a", type: "song", title: "Open Sky", key: "G" },
  { id: "b", type: "talk", title: "Announcements" },
  { id: "c", type: "song", title: "Harbor", song: { key: "C" } },
];
const manifest = { name: "song.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify({
  key: "G", markers: [{ at: 0, label: "Intro" }, { at: .5, label: "Slide", slide: 1 }, { at: 1, label: "Verse" }],
  stems: { "Other.wav": "cue" },
})) };

test.beforeEach(async ({ page }) => {
  await page.route("**/api/station", r => r.fulfill({ status: 503, json: {} }));
  await page.route("**/api/presenter", r => r.fulfill({ json: { service: { items } } }));
  await page.goto("/obs/pages/tracks.html");
});

test("rehearses aligned local stems against the service without changing Presenter", async ({ page }) => {
  const writes: string[] = [];
  page.on("request", r => { if (r.method() !== "GET") writes.push(r.url()); });
  const set = page.locator("#setlist");
  await expect(set).toContainText("Open Sky");
  await expect(set).not.toContainText("Announcements");
  await expect(set).toContainText("Harbor");
  await page.locator("#files").setInputFiles([wav("Bass.wav"), wav("01_COUNT-IN.wav"), wav("Other.wav"), manifest]);
  await expect(page.locator("#lanes canvas")).toHaveCount(3);
  await expect(page.locator("#monitor")).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator("#lanes button:disabled")).toHaveCount(2);
  const sections = page.locator("#sections button");
  await expect(sections).toHaveCount(2);
  const widths = await sections.evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().width));
  expect(widths[1] / widths[0]).toBeCloseTo(3, 1);
  await sections.nth(1).click();
  await expect(page.locator("#elapsed")).toHaveText("0:01");
  await page.locator("#loop").click();
  await page.locator("#play").click();
  await expect(page.locator("#elapsed")).toHaveText("0:02");
  await page.locator("#play").click();
  await expect(page.locator("#play")).toHaveAccessibleName("Play");
  await set.getByText("Harbor").click();
  await expect(page.locator("#play")).toBeDisabled();
  await page.locator("#files").setInputFiles([wav("Bass.wav"), manifest]);
  await expect(page.locator("#notice")).toContainText("key");
  await set.getByText("Open Sky").click();
  await expect(page.locator("#play")).toBeEnabled();
  await expect(page.locator("#loop")).toHaveAttribute("aria-pressed", "false");
  expect(writes).toEqual([]);
});

test("rejects unaligned stems and keeps the previous take", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("First.wav")]);
  await expect(page.locator("#play")).toBeEnabled();
  await page.locator("#files").setInputFiles([wav("Bass.wav"), wav("Keys.wav", 3)]);
  await expect(page.locator("#notice")).toContainText("length");
  await expect(page.locator("#lanes")).toContainText("First");
});

test("changing files disarms monitoring even during an asynchronous decode", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("First.wav")]);
  await page.locator("#lanes button").click();
  await expect(page.locator("#monitor")).toBeEnabled();
  await page.evaluate(() => {
    const read = File.prototype.arrayBuffer;
    File.prototype.arrayBuffer = async function() {
      await new Promise(resolve => setTimeout(resolve, 1000));
      return read.call(this);
    };
  });
  await page.locator("#files").setInputFiles([wav("Second.wav")]);
  await expect(page.locator("#notice")).toContainText("Reading");
  expect(await page.locator("#monitor").isDisabled()).toBe(true);
  await expect(page.locator("#lanes")).toContainText("Second");
  await expect(page.locator("#monitor")).toHaveAttribute("aria-pressed", "false");
});

test("restarting a loop from the end starts inside the selected section", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Bass.wav"), manifest]);
  await page.locator("#sections button").last().click();
  await page.locator("#loop").click();
  await page.locator("#seek").press("End");
  await page.locator("#play").click();
  expect(await page.locator("#elapsed").textContent()).toBe("0:01");
});

test("jumps to short sections with a keyboard-friendly selector", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Bass.wav"), manifest]);
  await page.locator("#jump").selectOption({ index: 1 }, { timeout: 1200 });
  await expect(page.locator("#elapsed")).toHaveText("0:01");
});

test("cue stems show timing but never enter the output graph", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.evaluate(() => {
    const start = AudioBufferSourceNode.prototype.start;
    AudioBufferSourceNode.prototype.start = function(...args) {
      document.body.dataset.sources = String(Number(document.body.dataset.sources || 0) + 1);
      return start.apply(this, args);
    };
  });
  await page.locator("#files").setInputFiles([wav("GuideVox.wav"), wav("ClickTrack.wav"), wav("Lead.wav")]);
  await page.locator("#play").click();
  expect(await page.locator("body").getAttribute("data-sources")).toBe("1");
});

test("rejected audio unlock leaves a stopped player ready to retry", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Keyboard.wav")]);
  await page.evaluate(() => {
    AudioContext.prototype.resume = async () => { throw Error("Audio device unavailable"); };
  });
  await page.locator("#play").click();
  await expect(page.locator("#notice")).toContainText("Could not start audio", { timeout: 1200 });
  await expect(page.locator("#play")).toHaveAttribute("aria-label", "Play");
});

test("MIDI follow status becomes unknown when Presenter disconnects", async ({ page }) => {
  await expect(page.locator("#followmode")).toContainText("following is off");
  await page.route("**/api/presenter", r => r.fulfill({ status: 503, json: {} }));
  await expect(page.locator("#connection")).toContainText("unavailable");
  await expect(page.locator("#followmode")).toHaveText("Unknown", { timeout: 1000 });
});

test("monitor only unmutes opted-in music and Stop disarms it", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.evaluate(() => {
    const create = AudioContext.prototype.createGain;
    AudioContext.prototype.createGain = function() {
      const gain = create.call(this);
      Object.defineProperty(document.body, "mixGain", { configurable: true, get: () => gain.gain.value });
      return gain;
    };
  });
  await page.locator("#files").setInputFiles([wav("CueVox.wav"), wav("SpokenCues.wav"), wav("Keys.wav")]);
  await expect(page.locator("#lanes button:disabled")).toHaveCount(2, { timeout: 1500 });
  await page.locator("#lanes button").last().click();
  await page.locator("#play").click();
  await expect(page.locator("body")).toHaveJSProperty("mixGain", 0);
  await page.locator("#monitor").click();
  await expect(page.locator("body")).toHaveJSProperty("mixGain", 0.5);
  await page.locator("#stop").click();
  await expect(page.locator("#monitor")).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator("body")).toHaveJSProperty("mixGain", 0);
});

test("compound cue names stay locked regardless of casing", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("CUEVOX.wav"), wav("vocalcues.wav"), wav("Bass.wav")]);
  await expect(page.locator("#lanes button:disabled")).toHaveCount(2, { timeout: 1500 });
});

test("a cached navigation cannot restore the prior user's files", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Bass.wav")]);
  await expect(page.locator("#lanes")).toContainText("Bass");
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true })));
  await expect(page.locator("#lanes canvas")).toHaveCount(0, { timeout: 1500 });
  await expect(page.locator("#play")).toBeDisabled();
  await expect(page.locator("#setlist")).not.toContainText("1 stems");
});

test("edits timed sections locally, switches songs and reopens a native song manifest", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  const original = {
    ...JSON.parse(manifest.buffer.toString()), bpm: 120, notes: "Keep this",
    usb: { CQ18T: { "Other.wav": 13 } },
  };
  const stems = [wav("Bass.wav"), wav("Other.wav")];
  await page.locator("#files").setInputFiles([...stems, { ...manifest, buffer: Buffer.from(JSON.stringify(original)) }]);
  await expect(page.locator("#sections button")).toHaveCount(2);
  await page.locator("#seek").press("Home");
  await page.locator("#seek").evaluate((s: HTMLInputElement) => {
    s.value = "2.5";
    s.dispatchEvent(new Event("input"));
  });
  await expect(page.locator("#elapsed")).toHaveText("0:02");
  await expect(page.getByRole("button", { name: "Split here" })).toBeEnabled({ timeout: 1200 });
  await page.locator("#split").click();
  await expect(page.locator("#sectionTime")).toHaveValue("2.5");
  await page.locator("#sectionName").fill("Bridge");
  await page.locator("#applySection").click();
  await expect(page.locator("#sections button")).toHaveCount(3);
  await page.locator("#editSection").click();
  await page.locator("#sectionName").fill("Last chorus");
  await page.locator("#sectionTime").fill("1");
  await page.locator("#applySection").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.locator("#sectionTime").fill("2.75");
  await page.locator("#applySection").click();
  await expect(page.locator("#current")).toContainText("Last chorus");
  await page.locator("#setlist button").last().click();
  await page.locator("#setlist button").first().click();
  await expect(page.locator("#sections button").last()).toHaveText("Last chorus");
  const downloaded = page.waitForEvent("download");
  await page.locator("#exportSong").click();
  const file = await downloaded;
  expect(file.suggestedFilename()).toBe("song.json");
  const output = await readFile(await file.path());
  expect(JSON.parse(output.toString())).toMatchObject({
    ...original, markers: [...original.markers, { at: 2.75, label: "Last chorus" }],
  });
  await page.locator("#sections button").last().click();
  await page.locator("#editSection").click();
  await page.locator("#removeSection").click();
  await expect(page.locator("#sections button")).toHaveCount(2);
  await page.locator("#files").setInputFiles([...stems, { ...manifest, buffer: output }]);
  await expect(page.locator("#sections button")).toHaveCount(3);
  await expect(page.locator("#lanes button:disabled")).toHaveCount(1);
});

test("section controls guard song edges and active playback", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Bass.wav")]);
  await expect(page.locator("#sections button")).toHaveText("Full song");
  await expect(page.locator("#split")).toBeDisabled({ timeout: 1200 });
  await page.locator("#editSection").click();
  await expect(page.locator("#sectionTime")).toBeDisabled();
  await expect(page.locator("#removeSection")).toBeDisabled();
  await page.keyboard.press("Escape");
  await page.locator("#play").click();
  await expect(page.locator("#editSection")).toBeDisabled();
  await page.locator("#play").click();
  await expect(page.locator("#editSection")).toBeEnabled();
  await page.locator("#seek").press("End");
  await expect(page.locator("#split")).toBeDisabled();
});

test("retrying a split after an oversized export inserts only one marker", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Bass.wav")]);
  await expect(page.locator("#sections button")).toHaveText("Full song");
  await page.locator("#seek").press("ArrowRight");
  await page.locator("#split").click();
  await page.locator("#sectionName").evaluate((field: HTMLInputElement) => field.value = "x".repeat(1024 * 1024));
  await page.locator("#applySection").click();
  await expect(page.locator("#editError")).toContainText("1 MB");
  await page.locator("#sectionName").fill("Break");
  await page.locator("#applySection").click();
  await expect(page.locator("#sections button")).toHaveCount(2, { timeout: 1200 });
});

test("a browser audition lock never rewrites an assigned Mac stem role", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  const stems = { "Rescue_Bass.wav": "music", "Guide.wav": "cue" };
  const usb = { CQ18T: { "Rescue_Bass.wav": 13, "Guide.wav": 16 } };
  await page.locator("#files").setInputFiles([
    wav("Rescue_Bass.wav"), wav("Guide.wav"),
    { ...manifest, buffer: Buffer.from(JSON.stringify({ stems, usb })) },
  ]);
  await page.locator("#editSection").click();
  await page.locator("#sectionName").fill("First verse");
  await page.locator("#applySection").click();
  expect(JSON.parse(await page.locator("#songText").inputValue())).toMatchObject({ stems, usb });
});

test("after natural playback ends the last section is editable", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Bass.wav", 1)]);
  await page.locator("#play").click();
  await expect(page.locator("#elapsed")).toHaveText("0:01");
  await expect(page.locator("#editSection")).toBeEnabled({ timeout: 1000 });
});

test("a Presenter key change detaches playback but retains applied edits for export", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Bass.wav")]);
  await page.locator("#editSection").click();
  await page.locator("#sectionName").fill("New intro");
  await page.locator("#applySection").click();
  await expect(page.locator("#sections")).toContainText("New intro");
  await page.route("**/api/presenter", r => r.fulfill({ json: { service: { items: [{ ...items[0], key: "A" }] } } }));
  await expect(page.locator("#deck")).toBeHidden();
  await expect(page.locator("#play")).toBeDisabled();
  const drafts = await page.locator("textarea").evaluateAll(nodes => nodes.map(t => t.value));
  expect(drafts.some(text => text.includes("New intro") && JSON.parse(text).key === "G")).toBe(true);
});

test("editing never assigns a role to an unassigned stem", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Rescue_Bass.wav")]);
  await expect(page.locator("#lanes button")).toBeDisabled();
  await page.locator("#editSection").click();
  await page.locator("#sectionName").fill("Opening");
  await page.locator("#applySection").click();
  expect(JSON.parse(await page.locator("#songText").inputValue())).not.toHaveProperty("stems");
});

test("an imported compact file still fits the importer after export", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  const markers = Array.from({ length: 18000 }, (_, slide) => ({ slide, label: "Line", at: 0 }));
  await page.locator("#files").setInputFiles([
    wav("Keys.wav"), { ...manifest, buffer: Buffer.from(JSON.stringify({ markers })) },
  ]);
  await expect(page.locator("#editSection")).toBeVisible();
  const text = await page.locator("#songText").inputValue();
  expect(Buffer.byteLength(text)).toBeLessThanOrEqual(1024 * 1024);
  expect(JSON.parse(text).markers.filter(m => m.slide != null)).toHaveLength(markers.length);
});

test("crowded sections have readable names and distinct jumps at their original times", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  const labels = ["Instrumental turnaround", "Tag", "Tag", "Chorus", "Pre-chorus"];
  const markers = Array.from({ length: 24 }, (_, n) => ({ at: n * 2, label: labels[n % labels.length] }));
  // Keep a very short cue and a long unbroken label in the same song.
  markers[2].at = 2.05;
  markers[23].label = "InstrumentalTurnaroundAndBuild";
  await page.locator("#files").setInputFiles([wav("Bass.wav", 48),
    { ...manifest, buffer: Buffer.from(JSON.stringify({ markers })) }]);
  await expect(page.locator("#sections button")).toHaveCount(24);
  for (const width of [1440, 375]) {
    await page.setViewportSize({ width, height: 820 });
    const readable = await page.evaluate(() => {
      const map = document.getElementById("sectionMap");
      const container = map?.clientWidth ? map : document.getElementById("sections")!;
      return Array.from(container.querySelectorAll("button")).filter(button =>
        button.scrollWidth > button.clientWidth || button.scrollHeight > button.clientHeight
      ).map(button => button.textContent);
    });
    expect(readable).toEqual([]);
    const jumps = page.locator("#sectionMap button");
    await expect(jumps.locator("span")).toHaveText(markers.map(m => m.label));
    await jumps.nth(22).click();
    await expect(page.locator("#elapsed")).toHaveText("0:44");
    await expect(jumps.nth(22)).toHaveAttribute("aria-current", "true");
    await expect(page.locator("#sections button").nth(22)).toHaveAttribute("aria-current", "true");
    await page.locator("#jump").selectOption({ index: 1 });
    await expect(jumps.nth(1)).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
});

test("sparse sections switch to the readable map only when space runs out", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.setViewportSize({ width: 1440, height: 900 });
  const markers = [{ at: 0, label: "Instrumental turnaround" }, { at: 2, label: "Verse" }];
  await page.locator("#files").setInputFiles([wav("Bass.wav"),
    { ...manifest, buffer: Buffer.from(JSON.stringify({ markers })) }]);
  await expect(page.locator("#sections button")).toHaveCount(2);
  await expect(page.locator("#sectionMap")).toBeHidden();
  await page.setViewportSize({ width: 375, height: 820 });
  await expect(page.locator("#sectionMap")).toBeVisible({ timeout: 1500 });
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(page.locator("#sectionMap")).toBeHidden();
});

const repeated = { ...manifest, buffer: Buffer.from(JSON.stringify({
  markers: ["Verse 1", "Chorus", "Bridge", "Chorus"].map((label, at) => ({ label, at })),
})) };

test("section family colors and repeat edits retain independent start times", async ({ page }) => {
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Bass.wav"), repeated]);
  await page.locator("#jump").selectOption({ index: 1 });
  await page.locator("#editSection").click();
  await page.locator("#sectionName").fill("Refrain");
  await page.locator("#sectionTime").fill("1.25");
  await page.locator("#applySection").click();
  const labels = page.locator("#sections button");
  await expect(labels.last()).toHaveText("Refrain", { timeout: 1200 });
  expect(JSON.parse(await page.locator("#songText").inputValue()).markers.map(m => m.at)).toEqual([0, 1.25, 2, 3]);
  const colors = await labels.evaluateAll(nodes => nodes.map(n => getComputedStyle(n).getPropertyValue("--part-color").trim()));
  expect(colors).toEqual(["#3f7bd9", "#d9476b", "#8a55d6", "#d9476b"]);
});

test("an explicit Presenter lock follows the exact repeat and shared rename", async ({ page }) => {
  const state = {
    rev: 1, live: { take: 0, showing: false },
    service: { items: [{...items[0], songId:"s", slides: ["Verse 1","Chorus","Bridge","Chorus"].map((label,part) =>
      ({label, part, section:[0,1,2,1][part], piece:0})) }] }
  };
  const calls: any[] = [];
  await page.route("**/api/presenter", async r => {
    if (r.request().method() === "POST") {
      const body = r.request().postDataJSON();
      calls.push(body);
      if (body.command === "section.rename") {
        state.service.items[0].slides.forEach(s => { if (s.section === body.section) s.label = body.label; });
      } else state.live.take++;
      state.rev++;
    }
    await r.fulfill({ json: state });
  });
  await page.reload();
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Bass.wav"), repeated]);
  await page.locator("#jump").selectOption({index:3});
  expect(calls).toEqual([]);
  await expect(page.getByRole("button", { name: "Lock to Presenter" })).toBeVisible({timeout:1500});
  await page.locator("#lock").click();
  await page.locator("#editSection").click();
  await page.locator("#sectionName").fill("Refrain");
  await page.locator("#applySection").click();
  await expect(page.locator("#sections button").nth(1)).toHaveText("Refrain");
  expect(calls[0]).toMatchObject({command:"section.rename", section:1, order:[0,1,2,1], label:"Refrain"});
  // Play can precede the next poll after a Presenter edit.
  const revision = state.rev;
  state.rev++;
  state.live.take++;
  await page.locator("#play").click();
  await expect.poll(() => calls[1]?.part).toBe(3);
  expect(calls[1]).toMatchObject({command:"tracks.take",rev:revision+1,parts:["Verse 1","Refrain","Bridge","Refrain"]});
  await page.locator("#stop").click();
  // Background tabs can keep playing audio without painting frames.
  await page.evaluate(() => { window.requestAnimationFrame = () => 0; });
  await page.locator("#play").evaluate((node: HTMLElement) => node.click());
  await expect.poll(() => calls.map(c => c.part), {timeout: 3000}).toContain(1);
});

test("Presenter reflow keeps the repeat, service removal skips its audio and remaps cues", async ({page}) => {
  const names = ["Verse 1","Chorus","Bridge"];
  let order = [2,0,1,1], rev = 1;
  const changes: any[] = [];
  await page.route("**/api/presenter", async route => {
    if (route.request().method() === "POST") {
      const req = route.request().postDataJSON();
      changes.push(req);
      if (req.command === "tracks.order") order = req.next;
      rev++;
    }
    const slides = order.flatMap((section,part) => Array.from({ length: section===1 ? 3 : 1 },
      (_,piece) => ({ label:names[section], part, section, piece })));
    await route.fulfill({json:{rev,live:{take:0},service:{items:[{...items[0],songId:"s",recordingRepeats:order.length === 3 && order[1]===2 ? [0,0,1] : undefined,slides}]}}});
  });
  await page.reload();
  await expect(page.locator("#setlist")).toContainText("Open Sky");
  await page.locator("#files").setInputFiles([wav("Bass.wav"), { ...manifest, buffer: Buffer.from(JSON.stringify({
    markers:["Verse 1","Chorus","Bridge","Chorus"].map((label,i)=>({label,at:[0,1,2.5,3.5][i]}))
  })) }]);
  await page.locator("#lock").click({timeout:1800});
  await expect(page.locator("#elapsed")).toHaveText("0:00", {timeout:900});
  order = [0,2,1];
  rev++;
  await expect(page.locator("#jump option")).toHaveCount(3);
  await expect(page.locator("#duration")).toHaveText("0:02", {timeout:1200});
  await page.locator("#lock").click();
  await page.locator("#lock").click();
  await expect(page.locator("#duration")).toHaveText("0:02",{timeout:900});
  order = [0,1,2,1];
  rev++;
  await expect(page.locator("#jump option")).toHaveCount(4);
  await page.locator("#jump").selectOption({index:2});
  await page.locator("#omit").click();
  await expect(page.locator("#duration")).toHaveText("0:03");
  expect(order).toEqual([0,1,1]);
  await expect(page.locator("#sections")).not.toContainText("Bridge");
  await page.locator("#jump").selectOption({index:2});
  await page.locator("#play").click();
  await expect.poll(()=>changes.at(-1)?.part).toBe(2);
  expect(changes.at(-1).parts).toEqual(["Verse 1","Chorus","Chorus"]);
});
