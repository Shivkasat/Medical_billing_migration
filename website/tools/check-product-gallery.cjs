// Run from repo root after a preview deploy; requires playwright-core and Chrome.
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '../..');
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH || path.join(root, 'backend/build/marketing-capture/node_modules/playwright-core'));
const origin = process.env.MEDIVERESE_CHECK_URL;
if (!origin) throw new Error('Set MEDIVERESE_CHECK_URL to the intended preview or production URL.');

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    for (const width of [1440, 390]) {
      const page = await browser.newPage({ viewport: { width, height: 950 }, reducedMotion: 'reduce' });
      page.setDefaultTimeout(90000);
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto(origin, { waitUntil: 'networkidle', timeout: 120000 });
      const gallery = page.locator('#platform');
      await gallery.scrollIntoViewIfNeeded();
      const films = await gallery.locator('select option').evaluateAll(items => items.map(item => ({ id: item.value, title: item.textContent })));
      assert.equal(films.length, 11, 'One approved Billing film and ten distinct modules');
      for (const film of films) {
        if (width > 715) await gallery.locator('.product-film-list').getByRole('button', { name: film.title, exact: true }).click();
        else await gallery.getByLabel('Choose a film').selectOption(film.id);
        const video = gallery.getByLabel(`${film.title} workflow video`, { exact: true });
        await page.waitForFunction(() => {
          const video = document.getElementById('workflow-player');
          return video && video.currentSrc.startsWith('blob:') && video.readyState >= 2;
        }, null, { timeout: 90000 });
        const info = await video.evaluate(async element => {
          const poster = new Image(); poster.src = element.poster; await poster.decode();
          element.muted = true; await element.play();
          await new Promise(resolve => setTimeout(resolve, 200));
          element.pause();
          await new Promise(resolve => {
            element.addEventListener('seeked', resolve, { once: true });
            element.currentTime = element.duration * 0.55;
          });
          return { duration: element.duration, width: element.videoWidth, height: element.videoHeight, time: element.currentTime };
        });
        assert(info.duration >= 14 && info.duration <= 24, JSON.stringify(info));
        assert.equal(info.width, 1920); assert.equal(info.height, 1080); assert(info.time > 1);
        if (film.id === 'website') await page.screenshot({ path: path.join(root, `backend/build/marketing-capture/gallery-locked-${width}.png`) });
        console.log(`${width}px ${film.title}: plays, seeks and poster loads (${info.duration.toFixed(2)}s)`);
      }
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'No horizontal overflow');
      assert.deepEqual(errors, [], 'No browser errors');
      assert((await page.getByRole('link', { name: /Download for Windows/ }).getAttribute('href')).includes('v' + require('../src/desktop-release.json').version));
      await page.close();
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
