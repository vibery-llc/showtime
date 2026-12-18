/**
 * The Stage look's in-show set (obs/pages/stage-overlay.html), opened the way OBS opens it.
 *
 * What it proves, at 1920 x 1080 and again in a 390 px wide window:
 * - With look "stage", the name sign, run sheet strip, tally lamp, prompt plate and camera bezel
 *   are drawn in one canvas. Each has opaque pixels where it sits, its shadow is partly
 *   transparent, and the middle of the frame is fully transparent.
 * - A piece left out of ?pieces= leaves its part of the frame transparent.
 * - StageOverlay.apply({ now }) turns the strip's flaps to the new words, and a message posted to
 *   the window does the same as apply.
 * - Once the pieces have settled, no more frames are drawn: the frame counter stops.
 * - A shutter cue closes the brass shutter over the whole frame and opens it again.
 * - The part clock counts down by one flap a second while it is told to run.
 * - In a real picture 390 px wide, every label (NOW, NEXT, LIVE, LEFT, QUESTION, the handle) and
 *   every line of words keeps a contrast of 4.5 to 1 and letters at least 5 px tall.
 * - A long name, handle or question never shrinks below letters 5 px tall at 390 px wide: the name
 *   takes the handle's room, and words that still do not fit end with an ellipsis.
 * - A piece moved with ?move= is drawn in its new place; the tally then stands on rods from below.
 * - A flap told to go back to what it showed while its last card is still falling ends on what it
 *   was last told, on the strip and on the clock.
 * - A patch with a value of the wrong type (a BigInt, a Symbol, a getter that throws) throws
 *   nothing, and a camera window outside the frame is cut to the frame or ignored.
 * - With the flat look (the default in kit.config.js) the page loads no three.js and draws nothing.
 * - A switch given as undefined is left as it was, and a camera window under 40 px inside the frame
 *   is ignored. A message from a page on another origin is ignored.
 * - A part longer than 99:59 holds the clock at 99:59 until less is left, and keeps its real time.
 * - A browser with WebGL 1 and no WebGL 2 gets the flat look without loading three.js.
 * - The report to the scene's own page: a frame that fails to draw, or a lost WebGL context, gives
 *   the flat Gameplay page its camera frame back, and the next frame that draws (or a restored context) hides it
 *   again. A report dated in the future counts as none. The prompt plate is reported on screen once
 *   as it slides in, and a clock holding at 99:59 retries a frame that failed on its next tick.
 * - Nothing is requested from the network, and the console and the page report no errors.
 *
 * Headless Chromium needs WebGL. On macOS this spec starts it on the GPU through ANGLE's Metal
 * backend; anywhere else, or with STAGE_GL=swiftshader, it uses SwiftShader, the software renderer.
 *
 * Screenshots land in test-results/proof/ (gitignored) as a side effect.
 */
import { expect, test, type Page } from "@playwright/test";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";

const PROOF = "test-results/proof";
const PAGE = "../obs/pages/stage-overlay.html";
const GPU = process.platform === "darwin" && process.env.STAGE_GL !== "swiftshader"
  ? ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist"]
  : ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"];

test.use({ launchOptions: { args: GPU } });

const ALL = "look=stage&pieces=sign,strip,tally,prompt,bezel,shutter&name=Charlie&handle=sparklehat"
  + "&now=Scripture+%26+clip&next=Discuss&left=02:46&live=1&question=What+stood+out+to+you+about+this+scene%3F"
  + "&bezel=1376,440,448,252";

// Where each piece sits in the 1920 x 1080 frame.
const AT = {
  sign: [330, 885], strip: [1560, 170], tally: [250, 150], lamp: [125, 120], prompt: [1490, 880],
  bezelEdge: [1600, 436], bezelSide: [1372, 600], bezelInside: [1600, 566], middle: [960, 540],
} as const;
// Where each piece's two shadows fall on the video: the tight one cast by the key light, close
// under the piece, and the soft wide one beyond it.
const SHADOWS = {
  sign: { tight: [400, 1010], wide: [400, 1070] },
  tally: { tight: [350, 215], wide: [350, 290] },
  strip: { tight: [1500, 310], wide: [1500, 380] },
  prompt: { tight: [1500, 1000], wide: [1500, 1060] },
  bezel: { tight: [1600, 454], wide: [1600, 530] },
} as const;

function watch(page: Page) {
  const errors: string[] = [];
  const outside: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("request", (request) => {
    if (!request.url().startsWith("http://127.0.0.1:8765/")) outside.push(request.url());
  });
  return { errors, outside };
}

async function open(page: Page, query: string) {
  await page.goto(`${PAGE}?${query}`);
  await page.waitForFunction(() => (window as any).StageOverlay && (window as any).StageOverlay.ready === true);
}

/** Waits until nothing is moving and the frame counter has stopped. */
async function settled(page: Page) {
  await page.waitForFunction(() => !(window as any).StageOverlay.moving, null, { timeout: 15000 });
  await page.waitForTimeout(150);
}

/** RGBA at points of the frame, read from a copy of the picture `width` px wide (1920 by default). */
function pixels(page: Page, points: readonly (readonly number[])[], width = 1920) {
  return page.evaluate(([pts, w]) => {
    const copy: HTMLCanvasElement = (window as any).StageOverlay.snapshot(w);
    const g = copy.getContext("2d")!;
    const k = (w as number) / 1920;
    return (pts as number[][]).map(([x, y]) => Array.from(g.getImageData(Math.round(x * k), Math.round(y * k), 1, 1).data));
  }, [points, width] as const);
}

const alpha = async (page: Page, point: readonly number[]) => (await pixels(page, [point]))[0][3];

/** Every pixel of a box, as one string, to tell whether the picture there changed. */
function patch(page: Page, x: number, y: number, w: number, h: number) {
  return page.evaluate(([x, y, w, h]) => {
    const copy: HTMLCanvasElement = (window as any).StageOverlay.snapshot(1920);
    return Array.from(copy.getContext("2d")!.getImageData(x, y, w, h).data).join(",");
  }, [x, y, w, h]);
}

const shown = (page: Page) => page.evaluate(() => (window as any).StageOverlay.shown());
const frames = (page: Page) => page.evaluate(() => (window as any).StageOverlay.frames as number);

for (const size of [{ name: "1920", width: 1920, height: 1080 }, { name: "390", width: 390, height: 844 }]) {
  test.describe(`in a ${size.name} px wide window`, () => {
    test.use({ viewport: { width: size.width, height: size.height } });

    test("every piece is drawn in one canvas, its shadow lands on the video, and the middle stays clear", async ({ page }) => {
      const seen = watch(page);
      await open(page, ALL);
      await settled(page);

      expect(await page.locator("canvas").count()).toBe(1);
      const box = await page.locator("canvas").boundingBox();
      expect(Math.round(box!.width)).toBe(size.width);
      expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).toBe("rgba(0, 0, 0, 0)");

      for (const piece of ["sign", "strip", "tally", "prompt", "bezelEdge", "bezelSide"] as const) {
        expect(await alpha(page, AT[piece]), piece).toBe(255);
      }
      // The middle of the frame is fully transparent: a grid of points across it.
      const grid: number[][] = [];
      for (let x = 800; x <= 1040; x += 40) for (let y = 480; y <= 620; y += 35) grid.push([x, y]);
      expect((await pixels(page, grid)).map((p) => p[3]), "middle of the frame").toEqual(grid.map(() => 0));
      // The camera shows through the bezel; only the edge of its soft shadow reaches the middle.
      expect(await alpha(page, AT.bezelInside), "inside the camera bezel").toBeLessThan(30);

      // Each piece's shadows darken the video without covering it: black and partly transparent,
      // the tight one much darker than the wide one.
      for (const [piece, spots] of Object.entries(SHADOWS)) {
        const [tight, wide] = await pixels(page, [spots.tight, spots.wide]);
        expect(tight[3], `${piece}: tight shadow`).toBeGreaterThan(90);
        expect(tight[3], `${piece}: tight shadow`).toBeLessThan(230);
        expect(wide[3], `${piece}: wide shadow`).toBeGreaterThan(4);
        expect(wide[3], `${piece}: wide shadow is fainter than the tight one`).toBeLessThan(tight[3] / 2);
        expect(Math.max(tight[0], tight[1], tight[2], wide[0], wide[1], wide[2]), `${piece}: shadows are black`).toBeLessThan(40);
      }

      expect(await shown(page)).toMatchObject({
        name: "Charlie", handle: "SPARKLEHAT", now: "SCRIPTURE & CLIP", next: "DISCUSS", left: "02:46", live: true,
        question: "What stood out to you about this scene?", shutter: "open",
      });
      await page.screenshot({ path: `${PROOF}/stage-overlay-${size.name}.png`, omitBackground: true });
      // The same picture over a mid-grey ground, to see the shadows as they fall on video.
      await page.evaluate(() => { document.documentElement.style.background = "#8a8f98"; });
      await page.screenshot({ path: `${PROOF}/stage-overlay-${size.name}-on-grey.png` });
      expect(seen.outside).toEqual([]);
      expect(seen.errors).toEqual([]);
    });

    test("a piece that is switched off leaves its part of the frame transparent", async ({ page }) => {
      const seen = watch(page);
      await open(page, "look=stage&pieces=strip,tally&now=Hello&left=00:30");
      await settled(page);
      expect(await alpha(page, AT.strip)).toBe(255);
      expect(await alpha(page, AT.tally)).toBe(255);
      for (const piece of ["sign", "prompt", "bezelSide", "middle"] as const) {
        expect(await alpha(page, AT[piece]), piece).toBe(0);
      }
      // Switched off while running, the strip goes too; switched back on, it returns.
      await page.evaluate(() => (window as any).StageOverlay.apply({ pieces: { strip: false } }));
      await settled(page);
      expect(await alpha(page, AT.strip)).toBe(0);
      await page.evaluate(() => (window as any).StageOverlay.apply({ pieces: { strip: true, sign: true } }));
      await settled(page);
      expect(await alpha(page, AT.strip)).toBe(255);
      expect(await alpha(page, AT.sign)).toBe(255);
      expect(seen.errors).toEqual([]);
    });

    test("apply({ now }) turns the strip, and then the drawing stops", async ({ page }) => {
      const seen = watch(page);
      await open(page, ALL);
      await settled(page);

      // Nothing is moving: no frame is drawn for a second.
      const resting = await frames(page);
      expect(resting).toBeGreaterThan(0);
      await page.waitForTimeout(1000);
      expect(await frames(page)).toBe(resting);
      // Applying what is already shown draws nothing either.
      await page.evaluate(() => (window as any).StageOverlay.apply({ now: "Scripture & clip", live: true }));
      await page.waitForTimeout(300);
      expect(await frames(page)).toBe(resting);

      const before = await patch(page, 1300, 85, 500, 35);
      await page.evaluate(() => (window as any).StageOverlay.apply({ now: "Play together", next: "Prayer" }));
      await page.waitForFunction((n) => (window as any).StageOverlay.frames > n, resting);
      expect((await shown(page)).moving).toContain("strip");
      await settled(page);
      expect(await shown(page)).toMatchObject({ now: "PLAY TOGETHER", next: "PRAYER", moving: [] });
      expect(await patch(page, 1300, 85, 500, 35)).not.toBe(before);

      const after = await frames(page);
      expect(after).toBeGreaterThan(resting + 10);
      await page.waitForTimeout(1000);
      expect(await frames(page)).toBe(after);
      await page.screenshot({ path: `${PROOF}/stage-overlay-${size.name}-next-part.png`, omitBackground: true });
      expect(seen.errors).toEqual([]);
    });
  });
}

/**
 * Reads the page as a person sees it at its own width, over a mid-grey ground. Each box is one
 * label or line of words, in pixels of the 1920 x 1080 frame. For each it returns the contrast
 * between ink and ground, and the tallest unbroken upright stroke of ink (the stem of an N, E, L,
 * T or a digit) in pixels of the picture.
 */
async function ink(page: Page, boxes: Record<string, number[]>, shot?: string) {
  await page.evaluate(() => { document.documentElement.style.background = "#8a8f98"; });
  const picture = (await page.screenshot(shot ? { path: shot } : {})).toString("base64");
  return page.evaluate(async ([picture, boxes]) => {
    const image = new Image();
    image.src = "data:image/png;base64," + picture;
    await image.decode();
    const copy = document.createElement("canvas");
    copy.width = image.width; copy.height = image.height;
    const g = copy.getContext("2d")!;
    g.drawImage(image, 0, 0);
    const k = image.width / 1920;
    const lum = (r: number, gr: number, b: number) => {
      const f = (v: number) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
      return 0.2126 * f(r) + 0.7152 * f(gr) + 0.0722 * f(b);
    };
    const out: Record<string, { contrast: number; tallest: number }> = {};
    for (const [name, [x, y, w, h]] of Object.entries(boxes as Record<string, number[]>)) {
      const X = Math.round(x * k), Y = Math.round(y * k), W = Math.round(w * k), H = Math.round(h * k);
      const d = g.getImageData(X, Y, W, H).data;
      const all: number[] = [];
      for (let i = 0; i < d.length; i += 4) all.push(lum(d[i], d[i + 1], d[i + 2]));
      const sorted = [...all].sort((a, b) => a - b);
      const dark = sorted[Math.floor(sorted.length * 0.05)], bright = sorted[Math.floor(sorted.length * 0.95)];
      const mid = (dark + bright) / 2;
      // The ink is whichever of light and dark covers less of the box.
      const inkIsLight = all.filter((v) => v > mid).length < all.length / 2;
      let tallest = 0;
      for (let cx = 0; cx < W; cx++) {
        let run = 0;
        for (let cy = 0; cy < H; cy++) {
          run = (all[cy * W + cx] > mid) === inkIsLight ? run + 1 : 0;
          tallest = Math.max(tallest, run);
        }
      }
      out[name] = { contrast: (bright + 0.05) / (dark + 0.05), tallest };
    }
    return out;
  }, [picture, boxes] as const);
}

test.describe("everything reads in a picture 390 px wide", () => {
  test.use({ viewport: { width: 390, height: 220 } });

  test("every label and every line of words keeps its contrast and letters at least 5 px tall", async ({ page }) => {
    await open(page, ALL);
    await settled(page);
    // In each box the ink and its ground must differ by at least 4.5 to 1, and the tallest
    // unbroken upright stroke of ink must be at least 5 px.
    const read = await ink(page, {
      "NOW label": [1020, 86, 146, 50], "NEXT label": [1018, 186, 148, 50], "LIVE label": [168, 96, 150, 54], "LEFT label": [340, 98, 146, 54],
      "QUESTION label": [1186, 720, 294, 52], "handle": [494, 856, 338, 70],
      "name": [100, 845, 270, 85], "now row": [1205, 78, 630, 50], "clock": [515, 92, 180, 58], "question": [1205, 795, 600, 140],
    }, `${PROOF}/stage-overlay-390-labels.png`);
    for (const [name, r] of Object.entries(read)) {
      expect(r.contrast, `${name}: contrast`).toBeGreaterThan(4.5);
      expect(r.tallest, `${name}: letters at least 5 px tall`).toBeGreaterThanOrEqual(5);
    }
  });

  test("a long name, handle or question shrinks no further than 5 px letters, and is cut short instead", async ({ page }) => {
    const LONG = "When Jesus asked the disciples who they thought he was, what do you think was going through their minds at that moment?";
    const cases: [string, Record<string, string>, string][] = [
      ["a 24-letter handle", { handle: "faithandfellowshiplive25" }, "handle"],
      ["a 31-letter name with a handle", { name: "Pastor Jonathan Whitfield-Moore", handle: "sparklehat" }, "name"],
      ["a 119-letter question", { question: LONG }, "question"],
      ["a 239-letter question", { question: LONG + " " + LONG }, "question"],
    ];
    const boxes: Record<string, number[]> = { handle: [494, 856, 338, 70], name: [100, 845, 270, 85], question: [1205, 795, 600, 140] };
    for (const [label, words, box] of cases) {
      const query = new URLSearchParams({
        look: "stage", pieces: "sign,strip,tally,prompt", name: "Charlie", handle: "sparklehat", now: "HOST", next: "DISCUSS", left: "02:46", live: "1",
        question: "What stood out to you about this scene?", ...words,
      });
      await open(page, query.toString());
      await settled(page);
      const read = (await ink(page, { [box]: boxes[box] }, `${PROOF}/stage-overlay-390-long-${box}.png`))[box];
      expect(read.contrast, `${label}: contrast`).toBeGreaterThan(4.5);
      expect(read.tallest, `${label}: letters at least 5 px tall`).toBeGreaterThanOrEqual(5);
    }
  });
});

test.describe("cues and the look switch", () => {
  test.use({ viewport: { width: 1920, height: 1080 } });

  test("a message posted to the window does what apply does", async ({ page }) => {
    const seen = watch(page);
    await open(page, ALL);
    await settled(page);
    const lit = (await pixels(page, [AT.lamp]))[0];
    await page.evaluate(() => window.postMessage({ stage: { live: false, name: "Guest", question: "Who do you see yourself as?" } }, "*"));
    await page.waitForFunction(() => (window as any).StageOverlay.shown().live === false);
    await settled(page);
    expect(await shown(page)).toMatchObject({ live: false, name: "Guest", question: "Who do you see yourself as?" });
    const dark = (await pixels(page, [AT.lamp]))[0];
    expect(lit[0]).toBeGreaterThan(200);
    expect(dark[0]).toBeLessThan(lit[0] - 80);
    // A message that is not for the overlay is ignored.
    const count = await frames(page);
    await page.evaluate(() => window.postMessage({ other: { live: true } }, "*"));
    await page.waitForTimeout(300);
    expect((await shown(page)).live).toBe(false);
    expect(await frames(page)).toBe(count);
    expect(seen.errors).toEqual([]);
  });

  test("the name sign swings up and the prompt plate slides away on their cues", async ({ page }) => {
    const seen = watch(page);
    await open(page, ALL.replace("bezel,", ""));          // without the bezel, whose soft shadow reaches the plate
    await settled(page);
    expect(await alpha(page, AT.prompt)).toBe(255);
    const down = await patch(page, 200, 840, 300, 90);
    await page.evaluate(() => (window as any).StageOverlay.apply({ sign: false, prompt: false }));
    await settled(page);
    expect(await shown(page)).toMatchObject({ sign: false, prompt: false });
    expect(await alpha(page, AT.prompt), "the plate has left the frame").toBe(0);
    expect(await patch(page, 200, 840, 300, 90), "the sign has moved").not.toBe(down);
    await page.evaluate(() => (window as any).StageOverlay.apply({ sign: true, prompt: true }));
    await settled(page);
    expect(await alpha(page, AT.prompt)).toBe(255);
    expect(await alpha(page, AT.sign)).toBe(255);
    expect(seen.errors).toEqual([]);
  });

  test("a shutter cue closes the shutter over the frame and opens it again", async ({ page }) => {
    const seen = watch(page);
    await open(page, ALL);
    await settled(page);
    const resting = await frames(page);
    await page.evaluate(() => {
      (window as any).heard = [];
      window.addEventListener("stageshutter", (event) => (window as any).heard.push((event as CustomEvent).detail));
      (window as any).StageOverlay.apply({ shutter: 1 });
    });
    await page.waitForFunction(() => (window as any).StageOverlay.shown().shutter === "closed");
    for (const point of [AT.middle, [200, 300], [1700, 800], [960, 60], [960, 1020]]) {
      expect(await alpha(page, point), `closed at ${point}`).toBe(255);
    }
    await page.screenshot({ path: `${PROOF}/stage-overlay-shutter-closed.png`, omitBackground: true });
    await page.waitForFunction(() => (window as any).StageOverlay.shown().shutter === "open");
    await settled(page);
    expect(await alpha(page, AT.middle)).toBe(0);
    expect(await page.evaluate(() => (window as any).heard)).toEqual(["closed", "open"]);
    // The same cue number again is not a new cue.
    const after = await frames(page);
    expect(after).toBeGreaterThan(resting + 20);
    await page.evaluate(() => (window as any).StageOverlay.apply({ shutter: 1 }));
    await page.waitForTimeout(400);
    expect(await frames(page)).toBe(after);
    expect(seen.errors).toEqual([]);
  });

  test("the part clock counts down a second at a time while it runs, and holds when it does not", async ({ page }) => {
    const seen = watch(page);
    await open(page, "look=stage&pieces=tally&left=00:03&run=1");
    await page.waitForFunction(() => (window as any).StageOverlay.shown().left === "00:00", null, { timeout: 8000 });
    await settled(page);
    const stopped = await frames(page);
    await page.waitForTimeout(1300);
    expect(await frames(page), "at zero the clock stops").toBe(stopped);
    expect((await shown(page)).left).toBe("00:00");

    await page.evaluate(() => (window as any).StageOverlay.apply({ left: 75, run: false }));
    await settled(page);
    const held = await frames(page);
    await page.waitForTimeout(1300);
    expect((await shown(page)).left).toBe("01:15");
    expect(await frames(page), "a held clock draws nothing").toBe(held);
    expect(seen.errors).toEqual([]);
  });

  test("a piece moved for a scene's windows is drawn in its new place, and the tally stands on rods from below", async ({ page }) => {
    const seen = watch(page);
    // Watch / Discuss puts the tally and the prompt plate in the band under the clip.
    await open(page, "look=stage&pieces=tally,prompt&move=tally:0:820,prompt:0:95&left=04:12");
    await settled(page);
    expect(await alpha(page, AT.tally), "the tally has left the top of the frame").toBe(0);
    expect(await alpha(page, [250, 970]), "and is in the band at the bottom").toBe(255);
    expect(await alpha(page, [270, 1060]), "on a rod that comes up from below").toBe(255);
    expect(await alpha(page, [266, 20]), "with no rod left at the top").toBe(0);
    expect(await alpha(page, [1490, 975])).toBe(255);
    // Moved back while running, it hangs from above again.
    await page.evaluate(() => (window as any).StageOverlay.apply({ move: { tally: [0, 0] } }));
    await settled(page);
    expect(await alpha(page, AT.tally)).toBe(255);
    expect(await alpha(page, [266, 20])).toBe(255);
    expect(await alpha(page, [250, 970])).toBe(0);
    expect(seen.errors).toEqual([]);
  });

  test("the camera bezel goes where the address puts it", async ({ page }) => {
    const seen = watch(page);
    // The Gameplay scene's camera window: 448 x 252 at 1376, 748.
    await open(page, "look=stage&pieces=bezel&bezel=1376,748,448,252");
    await settled(page);
    for (const point of [[1600, 744], [1600, 1004], [1372, 874], [1828, 874]]) {
      expect(await alpha(page, point), `frame at ${point}`).toBe(255);
    }
    expect(await alpha(page, [1600, 874]), "the camera shows through").toBeLessThan(30);
    expect(await alpha(page, AT.middle)).toBe(0);
    // Watch / Discuss: 448 x 448 at 1376, 96. The frame moves with one draw and no motion.
    const before = await frames(page);
    await page.evaluate(() => (window as any).StageOverlay.apply({ bezel: { x: 1376, y: 96, w: 448, h: 448 } }));
    await settled(page);
    expect(await frames(page)).toBe(before + 1);
    expect(await alpha(page, [1600, 92])).toBe(255);
    expect(await alpha(page, [1600, 320])).toBe(0);
    expect(await alpha(page, [1600, 1004])).toBe(0);
    await page.screenshot({ path: `${PROOF}/stage-overlay-bezel.png`, omitBackground: true });
    expect(seen.errors).toEqual([]);
  });

  test("a flap asked to go back while its last card is falling ends on the last value asked for", async ({ page }) => {
    const seen = watch(page);
    // The operator cuts away and straight back: the strip and the clock are told one thing and,
    // part way through turning to it, told what they showed before.
    for (const delay of [100, 300, 520, 600, 900]) {
      await open(page, "look=stage&pieces=strip,tally&now=Welcome&next=Clip&left=00:10");
      await settled(page);
      await page.evaluate(() => (window as any).StageOverlay.apply({ now: "Clip", next: "Discuss", left: 20 }));
      await page.waitForTimeout(delay);
      await page.evaluate(() => (window as any).StageOverlay.apply({ now: "Welcome", next: "Clip", left: 10 }));
      await settled(page);
      expect(await shown(page), `told back after ${delay} ms`).toMatchObject({ now: "WELCOME", next: "CLIP", left: "00:10" });
    }
    expect(seen.errors).toEqual([]);
  });

  test("a patch with a value of the wrong type changes nothing it should not, and throws nothing", async ({ page }) => {
    const seen = watch(page);
    await open(page, "look=stage&pieces=strip,tally,bezel&now=HOST&next=Discuss&left=00:30&bezel=1376,748,448,252");
    await settled(page);
    // A BigInt cannot be read as a place to move to. The message is still read, and nothing throws.
    await page.evaluate(() => window.postMessage({ stage: { now: "WATCH", move: { tally: [1n, 2n] } } }, "*"));
    await page.waitForTimeout(300);
    await settled(page);
    await page.evaluate(() => (window as any).StageOverlay.apply({ now: "WATCH" }));
    await page.waitForTimeout(300);
    await settled(page);
    expect(await shown(page)).toMatchObject({ now: "WATCH", next: "DISCUSS", left: "00:30" });
    // A Symbol, a BigInt or an object where a word, number or switch belongs is ignored, and the
    // keys beside it still apply.
    const threw = await page.evaluate(() => {
      try {
        (window as any).StageOverlay.apply({
          now: "PLAY", name: Symbol("x"), handle: 5n, left: Symbol("y"), live: Symbol("z"), bezel: { x: 1n, y: Symbol("q"), w: 448, h: 252 },
          pieces: 5, move: { tally: [Symbol("a"), 1] }, question: { toString() { throw new Error("no"); } },
        });
        (window as any).StageOverlay.apply({ bezel: "1,2,3", pieces: true, move: "tally:x:1n,::" });
        return "";
      } catch (error) { return String(error); }
    });
    expect(threw).toBe("");
    await settled(page);
    expect(await shown(page)).toMatchObject({ now: "PLAY", left: "00:30", bezel: { x: 1376, y: 748, w: 448, h: 252 } });
    // A patch whose reading throws (a getter) is left out whole: none of its keys apply.
    await page.evaluate(() => {
      const patch = { next: "PRAYER" } as any;
      Object.defineProperty(patch, "now", { enumerable: true, get() { throw new Error("no"); } });
      try { (window as any).StageOverlay.apply(patch); } catch (error) { (window as any).threw = String(error); }
    });
    await settled(page);
    expect(await page.evaluate(() => (window as any).threw)).toBeUndefined();
    expect(await shown(page)).toMatchObject({ now: "PLAY", next: "DISCUSS" });
    expect(seen.errors).toEqual([]);
  });

  test("a camera window is kept inside the frame, and one that cannot be used is ignored", async ({ page }) => {
    const seen = watch(page);
    await open(page, "look=stage&pieces=bezel&bezel=1376,748,448,252");
    await settled(page);
    const gameplay = { x: 1376, y: 748, w: 448, h: 252 };
    for (const bad of [{ x: 1e308, y: 0, w: 1e308, h: 100 }, { x: -5000, y: 0, w: 4000, h: 500 }, { x: 0, y: 0, w: 1e308, h: 20 }, { x: 100, y: 100, w: Infinity, h: 300 }]) {
      await page.evaluate((bad) => (window as any).StageOverlay.apply({ bezel: bad }), bad);
      await settled(page);
      expect((await shown(page)).bezel, JSON.stringify(bad)).toEqual(gameplay);
    }
    // The frame is still drawn where it was.
    for (const point of [[1600, 744], [1600, 1004], [1372, 874], [1828, 874]]) {
      expect(await alpha(page, point), `frame at ${point}`).toBe(255);
    }
    // A window partly outside the frame is cut to the part inside it.
    await page.evaluate(() => (window as any).StageOverlay.apply({ bezel: { x: 1700, y: 900, w: 448, h: 252 } }));
    await settled(page);
    expect((await shown(page)).bezel).toEqual({ x: 1700, y: 900, w: 220, h: 180 });
    await page.evaluate(() => (window as any).StageOverlay.apply({ bezel: { x: -100, y: -100, w: 548, h: 352 } }));
    await settled(page);
    expect((await shown(page)).bezel).toEqual({ x: 0, y: 0, w: 448, h: 252 });
    expect(await alpha(page, [452, 100]), "the frame's right side").toBe(255);
    // Under 40 px inside the frame is too small, measured before rounding: 39.6 px does not pass.
    for (const small of [{ x: 100, y: 100, w: 39.6, h: 300 }, { x: 1880.4, y: 100, w: 300, h: 300 }, "100,100,300,39.6"]) {
      await page.evaluate((small) => (window as any).StageOverlay.apply({ bezel: small }), small);
      await settled(page);
      expect((await shown(page)).bezel, JSON.stringify(small)).toEqual({ x: 0, y: 0, w: 448, h: 252 });
    }
    expect(seen.errors).toEqual([]);
  });

  test("a part longer than 99:59 holds the clock at 99:59 and keeps its real time", async ({ page }) => {
    const seen = watch(page);
    await open(page, "look=stage&pieces=tally&left=00:10");
    await settled(page);
    // 6002 s left: the drums show 99:59 until less than 6000 s are left, then count on from the
    // real time, so 99:58 shows about 4 s later, not 1 s later.
    const from = Date.now();
    await page.evaluate(() => (window as any).StageOverlay.apply({ left: 6002, run: true }));
    await page.waitForFunction(() => (window as any).StageOverlay.shown().left === "99:59");
    await page.waitForTimeout(1500);
    expect((await shown(page)).left, "held at 99:59").toBe("99:59");
    await page.waitForFunction(() => (window as any).StageOverlay.shown().left === "99:58", null, { timeout: 8000 });
    expect(Date.now() - from, "99:58 comes when 5998 s are left").toBeGreaterThan(3300);
    // Held at 99:59, a tick that does not change the drums draws nothing.
    await page.evaluate(() => (window as any).StageOverlay.apply({ left: 7200, run: true }));
    await settled(page);
    const held = await frames(page);
    await page.waitForTimeout(2200);
    expect(await frames(page), "no frame while the drums hold").toBe(held);
    expect(seen.errors).toEqual([]);
  });

  test("a strip with nothing to say and a clock with no part are not drawn; the lamp is", async ({ page }) => {
    const seen = watch(page);
    const DRUMS = [600, 125], LEFT_LABEL = [413, 125];
    await open(page, "look=stage&pieces=strip,tally");
    await settled(page);
    expect(await alpha(page, AT.strip), "the empty strip").toBe(0);
    // At most the edge of the short plate's soft shadow reaches where the clock was.
    expect(await alpha(page, DRUMS), "the clock with no time").toBeLessThan(40);
    expect(await alpha(page, LEFT_LABEL), "its LEFT label").toBeLessThan(40);
    expect(await alpha(page, AT.lamp), "the lamp").toBe(255);
    await page.screenshot({ path: `${PROOF}/stage-overlay-nothing-to-show.png`, omitBackground: true });
    // Words come: the strip is drawn. Time comes: the clock is.
    await page.evaluate(() => (window as any).StageOverlay.apply({ now: "Hello" }));
    await settled(page);
    expect(await alpha(page, AT.strip)).toBe(255);
    await page.evaluate(() => (window as any).StageOverlay.apply({ left: 2, run: true }));
    await settled(page);
    expect(await alpha(page, DRUMS)).toBe(255);
    // Counted down to zero while running, the clock stays: the part's time is up.
    await page.waitForFunction(() => (window as any).StageOverlay.shown().left === "00:00", null, { timeout: 6000 });
    await settled(page);
    expect(await alpha(page, DRUMS), "time is up").toBe(255);
    // The words and the part go: both go again.
    await page.evaluate(() => (window as any).StageOverlay.apply({ now: "", next: "", left: 0, run: false }));
    await settled(page);
    expect(await alpha(page, AT.strip)).toBe(0);
    expect(await alpha(page, DRUMS)).toBeLessThan(40);
    expect(await alpha(page, AT.lamp)).toBe(255);
    expect(seen.errors).toEqual([]);
  });

  test("a switch given as undefined is left as it was", async ({ page }) => {
    const seen = watch(page);
    await open(page, "look=stage&pieces=sign,tally,prompt&live=0&sign=1&prompt=0&run=0&left=00:20&question=Why%3F");
    await settled(page);
    const before = await shown(page);
    await page.evaluate(() => (window as any).StageOverlay.apply({ live: undefined, sign: undefined, prompt: undefined, run: undefined }));
    await page.evaluate(() => window.postMessage({ stage: { live: undefined, sign: undefined } }, "*"));
    await page.waitForTimeout(300);
    await settled(page);
    expect(await shown(page)).toMatchObject({ live: before.live, sign: before.sign, prompt: before.prompt, left: before.left });
    expect(before).toMatchObject({ live: false, sign: true, prompt: false, left: "00:20" });
    await page.waitForTimeout(1300);
    expect((await shown(page)).left, "the clock was not set running").toBe("00:20");
    expect(seen.errors).toEqual([]);
  });

  test("a message from a page on another origin is ignored, and one from this origin is taken", async ({ page }) => {
    const seen = watch(page);
    const stagePage = "http://127.0.0.1:8765/obs/pages/stage-overlay.html?look=stage&pieces=tally&live=0";
    const frameIt = (src: string) => {
      const f = document.createElement("iframe");
      f.id = "f"; f.src = src; f.width = "800"; f.height = "450";
      document.body.appendChild(f);
    };
    // A page on another origin: a small server of its own, reached as localhost, which the browser
    // counts as a different origin from 127.0.0.1.
    const other = createServer((_, response) => { response.setHeader("content-type", "text/html"); response.end("<!doctype html><body></body>"); });
    await new Promise<void>((done) => other.listen(0, "127.0.0.1", done));
    const port = (other.address() as AddressInfo).port;
    try {
      for (const [address, taken] of [[`http://localhost:${port}/`, false], ["http://127.0.0.1:8765/obs/pages/break.html", true]] as const) {
        await page.goto(address);
        await page.evaluate(frameIt, stagePage);
        await page.waitForFunction(() => window.frames.length === 1);
        const frame = page.frames().find((f) => f.url().includes("stage-overlay"))!;
        await frame.waitForFunction(() => (window as any).StageOverlay && (window as any).StageOverlay.ready === true);
        await page.evaluate(() => (document.getElementById("f") as HTMLIFrameElement).contentWindow!.postMessage({ stage: { live: true } }, "*"));
        await page.waitForTimeout(500);
        expect(await frame.evaluate(() => (window as any).StageOverlay.shown().live), address).toBe(taken);
      }
    } finally {
      other.close();
    }
    expect(seen.errors).toEqual([]);
  });

  test("with the flat look the page loads no three.js and draws nothing", async ({ page }) => {
    const seen = watch(page);
    const asked: string[] = [];
    page.on("request", (request) => asked.push(new URL(request.url()).pathname));
    // kit.config.js ships with the flat look, so the plain address is the fallback.
    await page.goto(`${PAGE}?name=Charlie&now=Welcome`);
    await page.waitForFunction(() => (window as any).StageOverlay);
    await page.waitForTimeout(400);
    expect(await page.evaluate(() => {
      const s = (window as any).StageOverlay;
      s.apply({ now: "Ignored" });
      return { on: s.on, ready: s.ready, frames: s.frames, three: typeof (window as any).THREE, stage: document.documentElement.dataset.stage };
    })).toEqual({ on: false, ready: false, frames: 0, three: "undefined", stage: "off" });
    expect(asked.filter((path) => /three|stage\/(?!boot)/.test(path))).toEqual([]);
    // Asked for in the address, the Stage look comes on for this visit.
    await open(page, "look=stage");
    expect(await page.evaluate(() => ({ on: (window as any).StageOverlay.on, stage: document.documentElement.dataset.stage }))).toEqual({ on: true, stage: "on" });
    expect(asked).toContain("/obs/pages/vendor/three.iife.min.js");
    // The flat pages are the same under either look: Hope's colours, and no three.js.
    asked.length = 0;
    await page.goto("../obs/pages/lower-third.html?look=stage&name=Charlie");
    await expect(page.locator(".lt__name")).toHaveText("Charlie");
    expect(await page.evaluate(() => document.documentElement.dataset.look)).toBe("hope");
    expect(asked.filter((path) => /three|stage\//.test(path))).toEqual([]);
    expect(seen.outside).toEqual([]);
    expect(seen.errors).toEqual([]);
  });
});

test.describe("the report to the scene's own page", () => {
  test.use({ viewport: { width: 1920, height: 1080 } });
  const STAGE = "look=stage&scene=Gameplay&pieces=sign,strip,tally,bezel&bezel=1376,748,448,252&name=Charlie&now=Hello&next=Watch&left=00:20";
  const KEY = "streamer-kit stage Gameplay";

  test("a frame that fails to draw gives the camera frame back, and the next frame that draws hides it again", async ({ page, context }) => {
    const seen = watch(page);
    await open(page, STAGE);
    await settled(page);
    const flat = await context.newPage();
    await flat.goto("../obs/pages/gameplay.html?look=stage&title=Show");
    await expect(flat.locator(".game-cam")).toBeHidden();
    // The renderer throws: the Stage page has stopped drawing, so the scene's page shows its camera frame.
    await page.evaluate(() => {
      const r = (window as any).Stage.renderer;
      (window as any).realRender = r.render;
      r.render = () => { throw new Error("boom"); };
      (window as any).StageOverlay.apply({ now: "Crash" });
    });
    await expect(flat.locator(".game-cam")).toBeVisible({ timeout: 6000 });
    expect(await page.evaluate(() => (window as any).StageOverlay.moving), "the draw loop is not left stuck").toBe(false);
    // The renderer works again: the next change draws, and the camera frame goes again.
    const before = await frames(page);
    await page.evaluate(() => { (window as any).Stage.renderer.render = (window as any).realRender; (window as any).StageOverlay.apply({ now: "After" }); });
    await settled(page);
    expect(await frames(page)).toBeGreaterThan(before + 5);
    expect((await shown(page)).now).toBe("AFTER");
    await expect(flat.locator(".game-cam")).toBeHidden({ timeout: 6000 });
    expect(seen.errors.filter((e) => !e.includes("boom"))).toEqual([]);
  });

  test("a lost WebGL context gives the camera frame back, and a restored one draws again and hides it", async ({ page, context }) => {
    const seen = watch(page);
    await open(page, STAGE);
    await settled(page);
    const picture = () => page.evaluate(() => Array.from((window as any).StageOverlay.snapshot(960).getContext("2d").getImageData(0, 0, 960, 540).data as Uint8ClampedArray));
    const lit = await picture();
    const flat = await context.newPage();
    await flat.goto("../obs/pages/gameplay.html?look=stage&title=Show");
    await expect(flat.locator(".game-cam")).toBeHidden();
    await page.evaluate(() => {
      (window as any).lose = (window as any).Stage.renderer.getContext().getExtension("WEBGL_lose_context");
      (window as any).lose.loseContext();
    });
    await expect(flat.locator(".game-cam")).toBeVisible({ timeout: 6000 });
    await page.evaluate(() => (window as any).lose.restoreContext());
    await expect(flat.locator(".game-cam")).toBeHidden({ timeout: 6000 });
    await settled(page);
    // Drawn again as before, the brass lit by its reflections: over every opaque pixel, the colour
    // differs from the picture before the loss by under 3 levels on average. Without the
    // reflections baked again it differs by about 79.
    const again = await picture();
    let sum = 0, count = 0;
    for (let i = 0; i < lit.length; i += 4) {
      if (lit[i + 3] < 200) continue;
      sum += Math.abs(lit[i] - again[i]) + Math.abs(lit[i + 1] - again[i + 1]) + Math.abs(lit[i + 2] - again[i + 2]);
      count++;
    }
    expect(count).toBeGreaterThan(10000);
    expect(sum / count, "mean colour difference after the context came back").toBeLessThan(3);
    expect(seen.errors).toEqual([]);
  });

  test("the prompt plate is reported on screen once as it slides in, though its spring overshoots", async ({ page }) => {
    const seen = watch(page);
    await open(page, "look=stage&scene=Watch&pieces=prompt&prompt=0&question=Why%3F");
    await settled(page);
    // Every report the page sends, and whether it names the plate.
    await page.evaluate(() => {
      const S = (window as any).Stage, real = S.report;
      (window as any).plate = [];
      S.report = (ok: boolean, shows: string[]) => { (window as any).plate.push(ok && (shows || []).includes("prompt")); real(ok, shows); };
    });
    await page.evaluate(() => (window as any).StageOverlay.apply({ prompt: true }));
    await settled(page);
    // The plate passes its resting place by about 0.1 and comes back: it is still reported once.
    expect(await page.evaluate(() => (window as any).plate)).toEqual([true]);
    await page.evaluate(() => (window as any).StageOverlay.apply({ prompt: false }));
    await settled(page);
    expect(await page.evaluate(() => (window as any).plate)).toEqual([true, false]);
    expect(seen.errors).toEqual([]);
  });

  test("a clock holding at 99:59 retries a frame that failed, on its next tick", async ({ page }) => {
    const seen = watch(page);
    await open(page, "look=stage&scene=Host&pieces=tally&left=7000&run=1");
    await settled(page);
    expect((await shown(page)).left).toBe("99:59");
    // One frame fails; nothing else is cued after it.
    await page.evaluate(() => {
      const r = (window as any).Stage.renderer, real = r.render;
      r.render = function () { r.render = real; throw new Error("boom once"); };
      (window as any).StageOverlay.apply({ live: true });
    });
    const failed = await frames(page);
    await page.waitForTimeout(2500);
    expect(await frames(page), "the clock's tick drew again").toBeGreaterThan(failed);
    expect(JSON.parse((await page.evaluate(() => localStorage.getItem("streamer-kit stage Host")))!).ok).toBe(true);
    // Healthy again, the held clock draws nothing more.
    const idle = await frames(page);
    await page.waitForTimeout(2200);
    expect(await frames(page)).toBe(idle);
    expect(seen.errors.filter((e) => !e.includes("boom once"))).toEqual([]);
  });

  test("a report dated in the future counts as no report", async ({ page }) => {
    await page.goto("../obs/pages/break.html");
    await page.evaluate((key) => localStorage.setItem(key, JSON.stringify({ ok: true, at: Date.now() + 3600e3, shows: ["tally", "bezel"] })), KEY);
    await page.goto("../obs/pages/gameplay.html?look=stage&title=Show");
    await page.waitForTimeout(5000);
    await expect(page.locator(".game-cam")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.dataset.stage)).toBe("off");
  });
});

test.describe("in a browser with WebGL 1 and no WebGL 2", () => {
  test("the Stage page loads no three.js and the scene's page keeps its parts", async ({ page }) => {
    const seen = watch(page);
    const asked: string[] = [];
    page.on("request", (request) => asked.push(new URL(request.url()).pathname));
    await page.addInitScript(() => {
      const real = HTMLCanvasElement.prototype.getContext as any;
      (HTMLCanvasElement.prototype as any).getContext = function (kind: string, ...rest: unknown[]) { return kind === "webgl2" ? null : real.call(this, kind, ...rest); };
    });
    await page.goto(`${PAGE}?look=stage&scene=Host`);
    await page.waitForTimeout(1500);
    expect(await page.evaluate(() => ({ on: (window as any).StageOverlay.on, stage: document.documentElement.dataset.stage }))).toEqual({ on: false, stage: "off" });
    expect(asked.filter((path) => /three|stage\/(?!boot)/.test(path))).toEqual([]);
    await page.goto("../obs/pages/gameplay.html?look=stage&title=Show");
    await page.waitForTimeout(500);
    await expect(page.locator(".game-cam")).toBeVisible();
    expect(seen.errors).toEqual([]);
  });
});
