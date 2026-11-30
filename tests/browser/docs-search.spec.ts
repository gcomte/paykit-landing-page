import { test, expect } from '@playwright/test';

for (const track of ['released', 'coming-soon'] as const) {
  for (const [device, viewport] of Object.entries({ desktop: { width: 1440, height: 900 }, phone: { width: 375, height: 812 } })) {
    test(`${track} ${device} search covers both tracks by default`, async ({ page, context, baseURL }) => {
      const entry = track === 'released' ? '/docs/released/overview' : '/docs';
      const other = track === 'released' ? 'coming-soon' : 'released';
      const label = track === 'released' ? 'Released' : 'Coming soon';
      const offOrigin: string[] = [];
      await context.route('**/*', async (route) => {
        if (new URL(route.request().url()).origin === new URL(baseURL!).origin) await route.continue();
        else { offOrigin.push(route.request().url()); await route.abort(); }
      });
      await page.setViewportSize(viewport);
      await page.goto(entry);
      await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
      if (device === 'phone') await page.getByRole('button', { name: 'Open Sidebar' }).click();
      const nav = page.locator('#nd-sidebar, #nd-sidebar-mobile').filter({ visible: true });
      await expect(nav).toHaveCount(1);
      await expect(nav.getByRole('link', { name: 'Point of Sale', exact: false })).toHaveAttribute('href', `/docs/${track}/point-of-sale`);
      expect(await nav.locator(`a[href^="/docs/${other}/"]`).count()).toBe(0);
      if (device === 'phone') {
        await page.keyboard.press('Escape');
        await expect(nav).toBeHidden();
      }
      const trigger = device === 'phone'
        ? page.locator('#nd-subnav').getByRole('button', { name: 'Open Search', exact: true })
        : nav.getByRole('button', { name: 'Search docs', exact: true });
      await expect(trigger).toBeVisible();
      await trigger.focus();
      await page.keyboard.press('Enter');
      const dialog = page.getByRole('dialog', { name: 'Search documentation' });
      const input = dialog.getByRole('searchbox', { name: 'Search terms' });
      await expect(input).toBeFocused();
      await expect(dialog.getByRole('combobox')).toHaveCount(0);
      await input.pressSequentially('point of sale');
      const firstQuery = page.waitForRequest((r) => new URL(r.url()).pathname === '/docs/search' && r.method() === 'POST');
      await input.press('Enter');
      expect((await firstQuery).postDataJSON()).toEqual({ query: 'point of sale', scope: 'all' });
      const local = dialog.locator(`a[href="/docs/${track}/point-of-sale"]`);
      const otherTrack = dialog.locator(`a[href="/docs/${other}/point-of-sale"]`);
      await expect(local).toContainText(label);
      await expect(otherTrack).toContainText(other === 'released' ? 'Released' : 'Coming soon');
      await input.fill('zzqnonexistentzzq');
      await input.press('Enter');
      await expect(dialog.getByText('No matching pages.')).toBeVisible();
      await expect(dialog.getByRole('link')).toHaveCount(0);
      await page.keyboard.press('Escape');
      await expect(dialog).not.toBeVisible();
      await expect(trigger).toBeFocused();
      await page.keyboard.press('Enter');
      await expect(input).toBeFocused();
      await expect(input).toHaveValue('');
      // Also exercise the native dialog cancel path (no focused search input),
      // then immediately reopen without allowing a deferred close to win.
      await dialog.getByRole('button', { name: 'Close' }).focus();
      await page.keyboard.press('Escape');
      await expect(dialog).not.toBeVisible();
      await expect(trigger).toBeFocused();
      await page.keyboard.press('Enter');
      await expect(input).toBeFocused();
      await input.fill('point of sale');
      await input.press('Enter');
      await expect(otherTrack).toBeVisible();
      const tabLimit = (await dialog.getByRole('link').count()) + 2;
      for (let i = 0; i < tabLimit && !(await otherTrack.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press('Tab');
      await expect(otherTrack).toBeFocused();
      await page.keyboard.press('Enter');
      await expect(page).toHaveURL(`/docs/${other}/point-of-sale`);
      await expect(page.getByRole('article')).toHaveAttribute('data-doc-version', other);
      expect(offOrigin).toEqual([]);
    });
  }
}

test('search endpoint rejects bad input and has no GET query interface', async ({ request }) => {
  for (const data of [{ query: 'paykit', scope: 'unknown' }, { query: 42, scope: 'all' }, { query: 'x'.repeat(201), scope: 'released' }]) {
    const response = await request.post('/docs/search', { data });
    expect(response.status()).toBe(400);
    expect(await response.json()).toEqual({ error: 'Invalid search request.' });
  }
  expect((await request.get('/docs/search')).status()).toBe(405);
  for (const scope of ['released', 'coming-soon']) {
    const response = await request.post('/docs/search', { data: { query: 'Encrypted Link', scope } });
    expect(response.status()).toBe(200);
    expect(response.headers()['cache-control']).toBe('no-store');
    const results = await response.json();
    expect(results.length).toBeGreaterThan(0);
    expect(results.every((hit: { track: string; url: string }) => hit.track === scope && hit.url.startsWith(`/docs/${scope}/`))).toBe(true);
  }
});

test('handled search failure is generic and recoverable', async ({ page }) => {
  const errors: string[] = [];
  page.on('console', (msg) => { if (msg.type() === 'error' || msg.type() === 'warning') errors.push(msg.text()); });
  await page.goto('/docs');
  const trigger = page.getByRole('button', { name: 'Search docs' });
  await trigger.click();
  const dialog = page.getByRole('dialog');
  await page.route('**/docs/search', (route) => route.fulfill({ status: 200, body: 'not JSON: do not expose raw error details' }));
  const input = dialog.getByRole('searchbox');
  await input.fill('point of sale');
  await input.press('Enter');
  await expect(dialog.getByRole('status')).toHaveText('Search is unavailable. Try again.');
  expect(errors).toContain('[docs-search] request unavailable response');
  expect(errors.join('\n')).not.toMatch(/point of sale|raw error details/);
  await page.unroute('**/docs/search');
  await input.press('Enter');
  await expect(dialog.locator('a[href="/docs/coming-soon/point-of-sale"]')).toBeVisible();
});
