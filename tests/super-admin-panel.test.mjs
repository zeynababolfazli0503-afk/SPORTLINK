import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const root = process.cwd();
const adminDir = path.join(root, 'admin');

function walkFiles(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walkFiles(full));
    else out.push(full);
  }
  return out;
}

test('admin entry point exists, is RTL Persian, and loads isolated CSS/JS', () => {
  const html = fs.readFileSync(path.join(adminDir, 'index.html'), 'utf8');
  assert.match(html, /lang="fa"/);
  assert.match(html, /dir="rtl"/);
  assert.match(html, /\/admin\/styles\/admin\.css/);
  assert.match(html, /\/admin\/js\/main\.js/);
  assert.doesNotMatch(html, /react/i);
  assert.doesNotMatch(html, /\/js\/app\.js/);
});

test('all admin JS modules contain zero React imports and zero native dialogs', () => {
  const jsFiles = walkFiles(path.join(adminDir, 'js')).filter((f) => f.endsWith('.js'));
  assert.ok(jsFiles.length >= 14, `Expected >=14 admin JS files, found ${jsFiles.length}`);
  for (const file of jsFiles) {
    const src = fs.readFileSync(file, 'utf8');
    assert.doesNotMatch(src, /from\s+['"]react['"]/, `React import found in ${file}`);
    assert.doesNotMatch(src, /\bwindow\.alert\s*\(/, `window.alert in ${file}`);
    assert.doesNotMatch(src, /\bwindow\.confirm\s*\(/, `window.confirm in ${file}`);
    assert.doesNotMatch(src, /\bwindow\.prompt\s*\(/, `window.prompt in ${file}`);
    assert.doesNotMatch(src, /\bwindow\.open\s*\(/, `window.open in ${file}`);
  }
});

test('AdminApi enforces session cookies, CSRF header on mutations, and super_admin gate', () => {
  const apiSrc = fs.readFileSync(path.join(adminDir, 'js/api.js'), 'utf8');
  assert.match(apiSrc, /credentials:\s*'include'/);
  assert.match(apiSrc, /X-CSRFToken/);
  assert.match(apiSrc, /\/api\/auth\/csrf\//);
  assert.match(apiSrc, /\/api\/panel\/super\/overview\//);
  assert.match(apiSrc, /\/api\/panel\/super\/clubs\//);
  assert.match(apiSrc, /\/api\/panel\/super\/managers\/assign\//);
  assert.match(apiSrc, /\/api\/panel\/super\/activity-logs\//);

  const authSrc = fs.readFileSync(path.join(adminDir, 'js/auth.js'), 'utf8');
  assert.match(authSrc, /role\s*!==\s*'super_admin'/);
});

test('admin utils enforce HTML escaping, URL sanitization, and CSV formula protection', async () => {
  const utils = await import('../admin/js/utils.js');
  assert.equal(utils.escapeHtml('<script>x</script>'), '&lt;script&gt;x&lt;/script&gt;');
  assert.equal(utils.safeUrl('javascript:alert(1)'), '');
  assert.equal(utils.safeUrl('https://sportlink.ir/page'), 'https://sportlink.ir/page');
  assert.equal(utils.safeUrl('/pages/clubs.html'), '/pages/clubs.html');
  assert.equal(utils.safeUrl('//evil.example/x'), '');
  assert.equal(utils.safeCsvCell('=1+1'), `"'=1+1"`);
  assert.equal(utils.safeCsvCell('باشگاه "تست"'), `"باشگاه ""تست"""`);
});

test('admin main.js wires all 11 navigation items including logout', () => {
  const mainSrc = fs.readFileSync(path.join(adminDir, 'js/main.js'), 'utf8');
  const routeKeys = [
    'dashboard',
    'clubs',
    'applications',
    'users',
    'managers',
    'sports',
    'geography',
    'analytics',
    'logs',
    'settings',
  ];
  for (const key of routeKeys) {
    assert.match(mainSrc, new RegExp(`key:\\s*'${key}'`), `Missing nav route: ${key}`);
  }
  assert.match(mainSrc, /id="admin-logout-btn"/);
  assert.match(mainSrc, /خروج از حساب/);
});

test('vite config exposes /admin/ entry point with path confinement', () => {
  const viteSrc = fs.readFileSync(path.join(root, 'vite.config.ts'), 'utf8');
  assert.match(viteSrc, /admin\/index\.html/);
  assert.match(viteSrc, /target\.startsWith\(adminDir \+ path\.sep\)/);
  assert.match(viteSrc, /!urlPath\.startsWith\('\/admin\/'\)/);
});
