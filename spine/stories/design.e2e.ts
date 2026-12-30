/** Verify keyboard operation and capture the same sample before and after advancing. */
import { expect, test } from '@playwright/test';

test('a volunteer can advance and clear without a station connection', async ({ page }) => {
  await page.goto('/iframe.html?id=presenter-cues--ready&viewMode=story');
  const output = page.getByRole('status');
  await expect(output).toHaveText('Cleared');
  const next = page.getByRole('button', { name: 'Next', exact: true });
  await next.focus();
  await page.screenshot({ path: 'test-results/proof/cues-ready.png' });
  await page.keyboard.press('Space');
  await expect(output).toHaveText('Welcome');
  await page.screenshot({ path: 'test-results/proof/cues-active.png' });
  await page.getByRole('button', { name: 'Clear' }).click();
  await expect(output).toHaveText('Cleared');
});

test('the catalog can change text size for booth-distance review', async ({ page }) => {
  await page.goto('/?path=/story/presenter-cues--ready');
  const preview = page.frameLocator('#storybook-preview-iframe');
  const output = preview.getByRole('status');
  await expect(output).toHaveCSS('font-size', '32px');
  await page.getByRole('tab', { name: /Controls/ }).click();
  await page.getByLabel('large', { exact: true }).check({ timeout: 3000 });
  await expect(output).toHaveCSS('font-size', '40px');
  await page.screenshot({ path: 'test-results/proof/catalog.png' });
});

test('wide controls tables stay inside the mobile documentation page', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  for (const component of ['status-equipment', 'presenter-cues']) {
    await page.goto(`/iframe.html?id=${component}--docs&viewMode=docs`);
    await expect(page.locator('.sbdocs table').first()).toBeVisible();
    expect(await page.evaluate(() => document.body.scrollWidth)).toBeLessThanOrEqual(375);
  }
});

test('the equipment story separates a disconnected OBS from working Presenter output', async ({ page }) => {
  await page.goto('/iframe.html?id=status-equipment--disconnected&viewMode=story');
  const obs = page.getByRole('listitem').filter({ hasText: 'Not answering' });
  await expect(obs).toBeVisible();
  await expect(obs.locator('svg')).toBeVisible({ timeout: 1500 });
  await expect(page.getByRole('listitem').filter({ hasText: 'Showing words' })).toBeVisible();
  await expect(page.getByRole('listitem').filter({ hasText: 'On Program' })).toHaveCount(0);
});
