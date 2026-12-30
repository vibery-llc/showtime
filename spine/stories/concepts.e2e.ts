/** Compare the same service and verify that changing layouts preserves the operator's place. */
import { expect, test } from '@playwright/test';

test('compare layouts without losing the active or cleared cue', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/iframe.html?id=presenter-concepts--focus&viewMode=story');
  const output = page.getByRole('status');
  const button = (name: string) => page.getByRole('button', { name, exact: true });
  await expect(output).toContainText('Light spills over the hills');
  await page.evaluate(() => document.fonts.ready);
  for (const name of ['Focus', 'Rundown', 'Storyboard']) {
    await button(name).click({ timeout: 2500 });
    await expect(output).toContainText('Light spills over the hills');
    // CSS backgrounds can still be downloading after the cue text appears.
    if (name !== 'Focus') {
      await page.locator('.art-1').evaluate(async slide => {
        const background = getComputedStyle(slide).backgroundImage;
        const image = new Image();
        image.src = background.match(/url\("([^"]+)"\)/)![1];
        await image.decode();
      });
    }
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: `test-results/proof/${name}.png`, fullPage: true });
  }
  await button('Next').focus();
  await page.keyboard.press('Space');
  await button('Focus').click();
  await expect(output).toContainText('We carry the morning');
  await button('Clear').click();
  await button('Rundown').click();
  await expect(output).toContainText('Cleared');
  await button('Next').click();
  await expect(output).toContainText('Footsteps on the riverbank');
  await button('Previous').click();
  await expect(output).toContainText('We carry the morning');
  await page.setViewportSize({width: 375, height: 812});
  for (const name of ['Focus', 'Rundown', 'Storyboard']) {
    await button(name).click();
    expect(await page.evaluate(() => document.body.scrollWidth)).toBe(375);
    await page.screenshot({ path: `test-results/proof/${name}-mobile.png`, fullPage: true });
  }
  await page.getByRole('button', { name: 'Show Closing' }).click();
  await expect(button('Next')).toBeDisabled();
  await button('Clear').click();
  await button('Restore').click();
  await expect(output).toContainText('See you next week');
});

test('repeated keyboard advance stops at the end without clearing the screen', async ({ page }) => {
  await page.goto('/iframe.html?id=presenter-concepts--rundown&viewMode=story');
  await page.getByRole('button', {name: 'Show Announcements'}).click();
  await page.getByRole('button', {name: 'Next', exact: true}).focus();
  await page.keyboard.press('Space');
  await page.keyboard.press('Space');
  await expect(page.getByRole('status')).toContainText('See you next week');
});

test('mobile Rundown shows the audience preview after jumps and output changes', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/iframe.html?id=presenter-concepts--rundown&viewMode=story');
  for (const name of ['Show Verse 2', 'Next', 'Clear', 'Restore']) {
    await page.getByRole('button', { name, exact: true }).click();
    await expect(page.getByRole('status')).toBeInViewport({ ratio: 0.95, timeout: 1500 });
  }
});

test('landscape phones keep the Rundown preview above the controls', async ({ page }) => {
  await page.setViewportSize({ width: 844, height: 390 });
  await page.goto('/iframe.html?id=presenter-concepts--rundown&viewMode=story');
  for (const name of ['Next', 'Clear']) {
    await page.getByRole('button', { name, exact: true }).click();
    await expect(page.getByRole('status')).toBeInViewport({ ratio: 0.95, timeout: 1500 });
  }
});

test('short desktop Rundown keeps Closing and its output visible together', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 640 });
  await page.goto('/iframe.html?id=presenter-concepts--rundown&viewMode=story');
  for (let i = 0; i < 4; i++) await page.getByRole('button', { name: 'Next', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Show Closing' })).toBeInViewport({ ratio: 0.95, timeout: 1500 });
  await expect(page.getByRole('status')).toBeInViewport({ ratio: 0.95 });
});
