/** Rehearse browsing and revising a sermon while the congregation still sees the song. */
import { test, expect } from '@playwright/test';

test('browsing a rundown item does not immediately put it on screen', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/iframe.html?id=presenter-workspace--sunday&viewMode=story');
  const output = page.getByRole('status');
  await expect(output).toContainText('Light spills over the hills');
  await page.evaluate(() => document.fonts.ready);
  await page.locator('[role=status] .lake').evaluate(async slide => {
    const image = new Image();
    image.src = getComputedStyle(slide).backgroundImage.match(/url\("([^"]+)"\)/)![1];
    await image.decode();
  });
  await page.screenshot({ path: 'test-results/proof/workspace-song.png' });
  await page.getByRole('button', { name: /Announcements/ }).first().click();
  await expect(output).toContainText('Light spills over the hills');
  await page.getByRole('button', { name: /A wider table/ }).first().click();
  await expect(page.getByRole('region', { name: 'Storyboard' }).getByRole('button')).toHaveCount(4);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: 'test-results/proof/workspace.png' });
  await page.getByRole('button', { name: 'Edit slides' }).click();
  const draft = page.getByLabel('Slide text');
  await draft.fill('Revised opening');
  await page.getByLabel('Theme').selectOption('paper');
  await page.screenshot({ path: 'test-results/proof/editor.png' });
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(output).toContainText('Light spills over the hills');
  await expect(page.getByRole('button', { name: /Show slide 1/ })).toHaveAccessibleName(/Revised opening/, { timeout: 900 });
  await page.getByRole('button', { name: /Show slide 1/ }).click();
  await expect(output).toContainText('Revised opening');
  await page.getByRole('button', { name: 'Edit slides' }).click();
  await draft.fill('A later revision');
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(output).toContainText('Revised opening');
  await page.getByRole('button', { name: /Show slide 1/ }).click();
  await expect(output).toContainText('A later revision');
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.body.scrollWidth)).toBe(375);
});

test('drafts keep the screen shape and flag copy that needs another slide', async ({ page }) => {
  await page.goto('/iframe.html?id=presenter-workspace--sunday&viewMode=story');
  await page.getByRole('button', { name: 'Edit slides' }).click();
  await page.getByLabel('Theme').selectOption('paper');
  await page.getByLabel('Slide text').fill('Welcome to the Sunday service. '.repeat(7));
  const frame = await page.locator('.draft .projection').boundingBox();
  expect(frame!.width / frame!.height).toBeCloseTo(16 / 9, 1);
  await expect(page.getByRole('button', { name: 'Save changes' })).toBeDisabled();
  await page.getByLabel('Slide text').fill('Welcome');
  await expect(page.getByRole('button', { name: 'Save changes' })).toBeEnabled();
});

test('the mobile transport stays reachable when Next opens a longer item', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/iframe.html?id=presenter-workspace--sunday&viewMode=story');
  await page.getByRole('button', { name: /Welcome/ }).first().click();
  await page.getByRole('button', { name: /Show slide 1/ }).click();
  const next = page.locator('.transport .next');
  await next.click();
  await expect(page.getByRole('status')).toBeInViewport({ ratio: 0.9, timeout: 1200 });
  await expect(next).toBeInViewport({ ratio: 0.9, timeout: 1200 });
});
