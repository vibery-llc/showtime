import { defineConfig } from '@playwright/test';

const baseURL = 'http://127.0.0.1:6016';
export default defineConfig({
  testDir: 'stories',
  testMatch: '**/*.e2e.ts',
  outputDir: 'test-results/storybook',
  use: { baseURL },
  webServer: {
    command: 'python3 -m http.server 6016 --bind 127.0.0.1 --directory storybook-static',
    url: baseURL + '/index.json',
  },
});
