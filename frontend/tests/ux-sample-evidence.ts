import type { Page } from '@playwright/test';
import { resolve } from 'node:path';

export async function uxSample(page: Page, scene: string) {
  const directory = process.env.MC_UX_SAMPLE_EVIDENCE;
  if (!directory) return;
  const initial = page.viewportSize();
  for (const [width, height] of [[1280, 720], [1366, 768], [1440, 900], [1920, 1080]]) {
    await page.setViewportSize({ width, height });
    await page.screenshot({ path: resolve(directory, `${scene}-${width}x${height}.png`), animations: 'disabled' });
  }
  if (initial) await page.setViewportSize(initial);
}
