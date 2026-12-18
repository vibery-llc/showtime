import { defineConfig } from "@playwright/test";

// Serves the spine folder, so pages resolve their ../ paths as they do for a person running it locally.
export default defineConfig({
  testDir: "test/e2e",
  testMatch: "**/*.e2e.ts",
  outputDir: "test-results/artifacts",
  reporter: "list",
  // Honor prefers-reduced-motion so bubble drift does not keep pickers "unstable"
  // for Playwright clicks. The page already turns off .sender animation then.
  use: { baseURL: "http://127.0.0.1:8765/site/", reducedMotion: "reduce" },
  webServer: {
    command: "python3 -m http.server 8765 --bind 127.0.0.1",
    url: "http://127.0.0.1:8765/kit.config.js",
    reuseExistingServer: false,
  },
});
