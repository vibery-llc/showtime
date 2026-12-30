// Reuse the spine's Playwright installation. Serve only the public landing page.
import { defineConfig } from "../spine/node_modules/@playwright/test";
const url = "http://127.0.0.1:19496";
export default defineConfig({
  testDir: "test/e2e",
  testMatch: "**/*.e2e.ts",
  outputDir: "../spine/test-results/site",
  use: { baseURL: url, reducedMotion: "reduce", viewport: { width: 1440, height: 900 } },
  webServer: { command: "python3 -m http.server 19496 --bind 127.0.0.1", url },
});
