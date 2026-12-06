// Renders the PWA icons in web/static/icons/ from icon.html.
// Dev-only: needs Playwright with Chromium (not an app dependency).
//   node scripts/app-icon/render.js [A|B|C|D]
const path = require('path');
const { chromium } = require('playwright');

const OPTION = process.argv[2] || 'A';
const SRC = 'file://' + path.join(__dirname, 'icon.html');
const OUT = path.join(__dirname, '..', '..', 'web', 'static', 'icons');

// [file, size, query]: r = rounded corners (transparent), m = maskable safe zone, t = tight crop
// Then: convert web/static/icons/favicon-32.png web/static/icons/favicon.ico (ImageMagick)
const ICONS = [
  ['icon-192.png', 192, 'r=1'],
  ['icon-512.png', 512, 'r=1'],
  ['icon-maskable-512.png', 512, 'm=1'],
  ['apple-touch-icon.png', 180, ''], // iOS rounds the corners itself and wants it opaque
  ['favicon-32.png', 32, 'r=1&t=1'], // t = mark enlarged so it reads at tab size
];

(async () => {
  const browser = await chromium.launch();
  for (const [file, size, query] of ICONS) {
    const page = await browser.newPage({ viewport: { width: 512, height: 512 }, deviceScaleFactor: size / 512 });
    await page.goto(`${SRC}?o=${OPTION}&${query}`);
    await page.evaluate(() => document.fonts.ready);
    await page.locator('#icon').screenshot({ path: path.join(OUT, file), omitBackground: true });
    await page.close();
  }
  await browser.close();
})();
