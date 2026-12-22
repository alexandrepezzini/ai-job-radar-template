import {spawn} from 'node:child_process';
import {createHash} from 'node:crypto';
import {mkdtemp, readFile, rm} from 'node:fs/promises';
import {createServer} from 'node:http';
import {createRequire} from 'node:module';
import {join} from 'node:path';
import {createInterface} from 'node:readline';
import {fileURLToPath, pathToFileURL} from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const require = createRequire(new URL('./ui-quality/package.json', import.meta.url));
const chrome = process.env.CHROME_PATH;
const viewports = [
  {width: 1280, height: 800, mobile: false},
  {width: 375, height: 812, mobile: true},
];
const themes = ['light', 'dark'];
const minimum = {accessibility: 0.95, performance: 0.90, 'best-practices': 0.95, seo: 0.90};
const axeDigest = '7dbfabdfc6062936d79c873ddbb5f811a1219fca3928bd8cc9dd81f1e65f4720';
const axeTags = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
const profilePanels = ['documents', 'profile-step', 'save-step', 'alerts-step', 'scan-step'];
const wizardPanels = ['step-1', 'step-2', 'step-3'];
const paths = [
  'index.html', 'landing.css', 'landing.mjs', 'setup.html', 'setup.css', 'setup.mjs',
  'jobs.html', 'jobs.css', 'jobs-viewer.mjs', 'profile.html', 'profile.css',
  'ats-optimizer.html', 'ats-optimizer.mjs', 'ats-optimizer.css', 'interview-simulator.mjs',
  'favicon.svg', 'og-image.png', 'locale-pref.mjs', 'demo-data.mjs',
  'status-banner.css', 'status-banner.mjs', 'nav-shell.css', 'nav-shell.mjs', 'feedback-modal.mjs', 'feedback-config.mjs',
  'session-keys.mjs',
  'profile.mjs', 'profile-data.mjs', 'profile-gemini.mjs', 'profile-publication.mjs', 'profile-suggestions.mjs',
  'github-provisioning.mjs', 'github-publication.mjs', 'github-scan-tracking.mjs', 'seal-secret.mjs',
  'pdf-extract.mjs', 'pdf-extract-worker.mjs',
  'vendor/pdfjs-6.5.438/pdf.min.mjs', 'vendor/pdfjs-6.5.438/pdf.worker.min.mjs',
  'vendor/libsodium-0.8.4/libsodium-wrappers.js', 'vendor/libsodium-0.8.4/libsodium.js',
];

async function serveDocs() {
  const assets = new Map(await Promise.all(paths.map(async path => [`/${path}`, await readFile(join(root, 'docs', path))])));
  const server = createServer((request, response) => {
    const path = request.url;
    if (request.method !== 'GET' || request.headers.host !== `127.0.0.1:${server.address().port}`) {
      response.writeHead(403).end();
    } else if (path === '/robots.txt') {
      response.writeHead(200, {'Content-Type': 'text/plain; charset=utf-8'}).end('User-agent: *\n');
    } else if (path === '/favicon.ico') {
      response.writeHead(204).end();
    } else if (!assets.has(path)) {
      response.writeHead(404).end();
    } else {
      const types = {
        html: 'text/html', css: 'text/css', svg: 'image/svg+xml', png: 'image/png',
        mjs: 'text/javascript', js: 'text/javascript',
      };
      const type = types[path.split('.').at(-1)];
      response.writeHead(200, {
        'Content-Type': type === 'image/png' ? type : `${type}; charset=utf-8`,
        'X-Content-Type-Options': 'nosniff',
      });
      response.end(assets.get(path));
    }
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return server;
}

async function checkWizardContract(url, token) {
  const headers = {'X-Setup-Token': token};
  for (const [options, expected] of [
    [{}, 403],
    [{headers: {'X-Setup-Token': 'invalid'}}, 403],
    [{headers: {...headers, 'Sec-Fetch-Site': 'cross-site'}}, 403],
    [{headers, method: 'POST'}, 405],
    [{headers}, 200],
  ]) {
    const response = await fetch(url, {...options, redirect: 'error', signal: AbortSignal.timeout(5_000)});
    await response.body?.cancel();
    if (response.status !== expected) {
      throw new Error(`Synthetic wizard contract: expected HTTP ${expected}, got ${response.status}`);
    }
  }
}

async function wizardStartup(child) {
  const lines = createInterface({input: child.stdout});
  let timer;
  try {
    return await new Promise((resolve, reject) => {
      timer = setTimeout(() => reject(new Error('Synthetic wizard startup timed out')), 10_000);
      child.once('error', () => reject(new Error('Cannot start the configured Python executable')));
      lines.once('close', () => reject(new Error('Synthetic wizard exited; check Python and locked runtime dependencies')));
      lines.once('line', line => {
        const match = /^(\d{1,5}) ([\w-]{43})$/.exec(line);
        const port = Number(match?.[1]);
        if (!match || port < 1 || port > 65_535) return reject(new Error('Invalid synthetic wizard startup response'));
        resolve({url: `http://127.0.0.1:${port}/`, token: match[2]});
      });
    });
  } finally {
    clearTimeout(timer);
    lines.close();
  }
}

function checkLighthouse(lhr, mode, dimensions, problems) {
  if (!lhr || lhr.runtimeError) {
    problems.push(`Lighthouse ${mode} runtime failure: ${lhr?.runtimeError?.code ?? 'no report'}`);
    return 'unavailable';
  }
  if (mode === 'navigation' && (lhr.configSettings.screenEmulation.width !== dimensions.width ||
    lhr.configSettings.screenEmulation.height !== dimensions.height)) {
    problems.push('Lighthouse used unexpected emulation dimensions');
  }
  const limits = mode === 'navigation' ? minimum : {accessibility: minimum.accessibility};
  return Object.entries(limits).map(([category, floor]) => {
    const result = lhr.categories[category];
    if (!(typeof result?.score === 'number' && result.score >= floor)) {
      const failed = result?.auditRefs.filter(({id, weight}) => weight > 0 && lhr.audits[id]?.score < 1)
        .map(({id}) => id) ?? [];
      problems.push(`Lighthouse ${mode} ${category}: expected >= ${floor * 100}; contributing audits: ${failed.join(', ') || 'none reported'}`);
    }
    return `${category}=${typeof result?.score === 'number' ? result.score * 100 : 'n/a'}/${floor * 100} min`;
  }).join(' ');
}

async function activate(page, state) {
  if (state.atsResults) {
    await page.type('#resume-text', 'Fixture Person\nfixture@example.invalid\nExperience\n- Used Python in 2024');
    await page.type('#ats-job', 'Python and Kubernetes');
    await page.click('#analyze');
    const verified = await page.$eval('#results', node => !node.hidden &&
      node.querySelector('#gaps').textContent === 'kubernetes');
    if (!verified) throw new Error('expected optimizer diagnostics for the fixture');
  }
  if (state.select) await page.click(state.select);
  if (state.wizardStep >= 2) await page.click('#btn-n2');
  if (state.wizardStep === 3) await page.click('#btn-n3');
  if (!state.panel) return;
  // Assert the requested panel and only that panel is visible; a failed action cannot audit step one twice.
  const active = await page.evaluate(ids => ids.filter(id => {
    const element = document.getElementById(id);
    return element && !element.hidden && element.getClientRects().length > 0;
  }), state.profileStep ? profilePanels : wizardPanels);
  const current = state.profileStep && await page.$$eval('#setup-stepper [aria-current="step"]',
    buttons => buttons.map(button => button.dataset.step));
  if (active.length !== 1 || active[0] !== state.panel ||
    (state.profileStep && (current.length !== 1 || current[0] !== String(state.profileStep)))) {
    throw new Error(`expected active panel #${state.panel}; found ${active.join(', ') || 'none'}`);
  }
}

async function auditCase({browser, state, dimensions, theme, lighthouse, pa11y, axe, origins}) {
  const {width, height, mobile} = dimensions;
  const label = `${state.name} ${width}x${height} ${theme}`;
  const context = await browser.createBrowserContext();
  const problems = [];
  const results = [];
  const blocked = new Set();
  const viewport = {width, height, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 1};
  let stage = 'browser page setup';
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(10_000);
    await page.setViewport(viewport);
    await page.emulateMediaFeatures([{name: 'prefers-color-scheme', value: theme}]);
    await page.setBypassServiceWorker(true);
    await page.setRequestInterception(true);
    page.on('request', request => {
      const target = new URL(request.url());
      const allowed = ['data:', 'blob:'].includes(target.protocol) ||
        (request.method() === 'GET' && origins.has(target.origin));
      if (!allowed) blocked.add(`${request.method()} ${target.origin}`);
      // Never send the fixture token to other paths, origins, or methods.
      const overrides = state.wizardToken && request.method() === 'GET' &&
        target.href === state.url && request.isNavigationRequest()
        ? {headers: {...request.headers(), 'x-setup-token': state.wizardToken}}
        : {};
      void (allowed ? request.continue(overrides) : request.abort()).catch(() => {
        problems.push('Browser request interception failed');
      });
    });
    page.on('pageerror', () => problems.push('Unhandled page JavaScript exception'));
    page.on('response', response => {
      if (response.status() >= 400 && new URL(response.url()).pathname !== '/favicon.ico') {
        problems.push(`HTTP ${response.status()} for ${new URL(response.url()).pathname}`);
      }
    });
    const mode = state.select || state.atsResults || state.wizardStep > 1 ? 'snapshot' : 'navigation';
    const flags = {
      logLevel: 'silent', locale: 'en-US', formFactor: mobile ? 'mobile' : 'desktop',
      screenEmulation: {width, height, mobile, deviceScaleFactor: 1, disabled: false},
      throttlingMethod: 'provided', maxWaitForLoad: 15_000,
      onlyCategories: mode === 'navigation' ? Object.keys(minimum) : ['accessibility'],
    };
    if (mode === 'navigation') {
      stage = 'Lighthouse navigation';
      let result = await lighthouse.navigation(page, state.url, {flags});
      if (typeof result?.lhr?.categories?.performance?.score !== 'number') {
        result = await lighthouse.navigation(page, state.url, {flags});
      }
      results.push(`Lighthouse navigation ${checkLighthouse(result?.lhr, mode, dimensions, problems)}`);
      // Lighthouse ends navigation by clearing device metrics. Restore our explicit viewport for DOM audits.
      await page.setViewport(viewport);
    } else {
      stage = 'local fixture navigation';
      await page.goto(state.url, {waitUntil: 'load'});
    }
    stage = 'state verification';
    if (page.url() !== state.url) throw new Error('unexpected navigation');
    await activate(page, state);
    if (!state.wizardStep) {
      await page.$eval('link[rel="icon"]', async link => {
        const icon = new Image();
        icon.src = link.href;
        await icon.decode();
      });
      if ((state.name === 'landing' || state.name === 'guide') &&
          !await page.$eval('#browser-wizard', link => link.offsetHeight >= 44)) {
        throw new Error('primary CTA is below 44 px');
      }
      const toggle = '.nav-shell-toggle';
      const nav = '#primary-navigation';
      const navigation = await page.$eval(nav, node => ({
        visible: node.checkVisibility(),
        links: [...node.querySelectorAll('a')].map(link => link.getAttribute('href')),
        current: [...document.querySelectorAll('header.nav-shell [aria-current="page"]')].map(link => link.href),
      }));
      if (navigation.visible === mobile ||
          navigation.links.join(',') !== 'profile.html,jobs.html,ats-optimizer.html,setup.html' ||
          navigation.current.length !== 1 || navigation.current[0] !== state.url) {
        throw new Error('unexpected primary navigation state');
      }
      if (!state.select && !state.atsResults) {
        await page.click('.nav-shell-feedback');
        await page.waitForSelector('.feedback-dialog[open]');
        await page.keyboard.press('Escape');
        await page.waitForFunction(() => !document.querySelector('.feedback-dialog') &&
          document.activeElement.matches('.nav-shell-feedback'));
      }
      if (mobile) {
        await page.focus(toggle);
        await page.keyboard.press('Enter');
        await page.keyboard.press('Tab');
        if (!await page.$eval(`${nav} a`, link => link === document.activeElement)) {
          throw new Error('menu links missing from keyboard navigation');
        }
        await page.keyboard.press('Escape');
        if (!await page.$eval(toggle, button => button === document.activeElement &&
            button.getAttribute('aria-expanded') === 'false' &&
            !document.getElementById(button.getAttribute('aria-controls')).checkVisibility())) {
          throw new Error('Escape did not close the menu and restore focus');
        }
        await page.keyboard.press('Space');
        if (!await page.$eval(nav, node => node.checkVisibility())) throw new Error('menu did not reopen');
      }
    }
    const size = await page.evaluate(() => [innerWidth, innerHeight, document.documentElement.scrollWidth]);
    if (size[0] !== width || size[1] !== height || size[2] > width) {
      problems.push(`viewport/reflow: expected ${width}x${height} without overflow; inner ${size[0]}x${size[1]}, scrollWidth=${size[2]}`);
    }
    // Measure visible, enabled controls. Inline links inside prose follow WCAG's inline exception.
    const layout = await page.evaluate(() => {
      const visible = node => node.checkVisibility() && !node.closest('[hidden]');
      const label = node => node.id || node.getAttribute('data-step') || node.tagName.toLowerCase();
      const targets = [...document.querySelectorAll('button:not(:disabled), select:not(:disabled), input:not(:disabled), summary, a[href]')]
        .filter(node => visible(node) && !(node.matches('a') && node.parentElement?.matches('p, li') &&
          [...node.parentElement.childNodes].some(child => child.nodeType === Node.TEXT_NODE && child.textContent.trim())))
        .map(node => ({node, rect: node.getBoundingClientRect()}));
      const small = targets.filter(({rect}) => rect.width < 24 || rect.height < 24).map(({node}) => label(node));
      const dense = [];
      for (const [index, a] of targets.entries()) {
        for (const b of targets.slice(index + 1)) {
          if (a.node.parentElement !== b.node.parentElement) continue;
          const x = Math.max(a.rect.left - b.rect.right, b.rect.left - a.rect.right, 0);
          const y = Math.max(a.rect.top - b.rect.bottom, b.rect.top - a.rect.bottom, 0);
          if (Math.hypot(x, y) < 8) dense.push(`${label(a.node)}/${label(b.node)}`);
        }
      }
      const headings = [...document.querySelectorAll('main :is(h1,h2,h3,h4,h5,h6)')].filter(visible);
      const skipped = headings.filter((node, i) => i && +node.tagName[1] > +headings[i - 1].tagName[1] + 1).map(label);
      const nav = document.querySelector('body > header.nav-shell');
      const mainEl = document.querySelector('body > header.nav-shell + main');
      const hero = document.querySelector('main > header.hero');
      const shell = nav ? {
        navH: nav.getBoundingClientRect().height,
        mainW: mainEl ? mainEl.getBoundingClientRect().width : 0,
        heroW: hero ? hero.getBoundingClientRect().width : 0,
        heroBg: hero ? getComputedStyle(hero).backgroundColor : '',
      } : null;
      return {small, dense, skipped, banners: document.querySelectorAll('.status-banner[data-tone]').length, shell};
    });
    if (!state.wizardStep && !layout.banners) problems.push('Missing semantic status banners');
    if (!state.wizardStep && (!layout.shell || layout.shell.heroW < 250)) problems.push('Missing unified page hero banner');
    if (state.shellGroup && layout.shell) state.shellGroup.push({name: state.name, ...layout.shell});
    if (layout.small.length) problems.push(`Targets below 24px: ${layout.small.join(', ')}`);
    if (layout.skipped.length) problems.push(`Skipped heading levels: ${layout.skipped.join(', ')}`);
    if (layout.dense.length) problems.push(`Spacing below 8px: ${layout.dense.join(', ')}`);
    if (mode === 'snapshot') {
      stage = 'Lighthouse snapshot';
      const result = await lighthouse.snapshot(page, {flags});
      results.push(`Lighthouse snapshot ${checkLighthouse(result?.lhr, mode, dimensions, problems)}`);
    }
    stage = 'Pa11y HTML_CodeSniffer';
    const {issues} = await pa11y(state.url, {
      browser, page, ignoreUrl: true, viewport, userAgent: null, runners: ['htmlcs'],
      standard: 'WCAG2AA', includeWarnings: true, includeNotices: true, timeout: 15_000,
    });
    const counts = {error: 0, warning: 0, notice: 0};
    for (const {type, code, selector, message} of issues) {
      if (!Object.hasOwn(counts, type)) throw new Error('unexpected Pa11y issue severity');
      counts[type]++;
      if (type === 'error') problems.push(`Pa11y ${code} ${selector}: ${message}`);
    }
    results.push(`Pa11y errors=${counts.error}/0 max warnings=${counts.warning} notices=${counts.notice}`);
    stage = 'axe-core';
    // DevTools evaluation keeps the original page CSP; the vendored bundle is not served or remotely loaded.
    await page.evaluate(axe);
    const violations = await page.evaluate(async tags => (await globalThis.axe.run({runOnly: {type: 'tag', values: tags}}))
      .violations.map(({id, impact, nodes}) => ({id, impact, targets: nodes.map(node => node.target)})), axeTags);
    for (const {id, impact, targets} of violations) problems.push(`axe ${id} (${impact}): ${JSON.stringify(targets)}`);
    results.push(`axe violations=${violations.length}/0 max`);
  } catch (error) {
    // Audit tool errors may contain the bootstrap URL. Report the stage without raw tool output.
    problems.push(`${stage} failed (${error.name})${stage === 'state verification' ? `: ${error.message}` : ''}`);
  } finally {
    await context.close();
  }
  for (const target of blocked) problems.push(`blocked non-fixture request: ${target}`);
  console.log(`${problems.length ? 'FAIL' : 'PASS'} ${label}: ${results.join(' | ') || 'no completed audits'}`);
  for (const problem of new Set(problems)) console.error(`  ${label}: ${problem}`);
  return problems.length === 0;
}

async function launchAuditBrowser(puppeteer, scratch) {
  try {
    return await puppeteer.launch({
      executablePath: chrome, headless: true, userDataDir: join(scratch, 'chrome-profile'),
      // Linux Chrome puts its singleton socket under TMPDIR (107 usable path bytes).
      // Keep that path short while keeping HOME and the data profile private.
      env: {
        PATH: process.env.PATH, HOME: scratch, LANG: 'en_US.UTF-8',
        TMPDIR: process.platform === 'linux' ? process.env.TMPDIR || '/tmp' : scratch,
      },
      args: ['--disable-background-networking', '--disable-component-update', '--disable-sync',
        '--lang=en-US', '--proxy-server=http://127.0.0.1:1', '--proxy-bypass-list=127.0.0.1',
        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],
    });
  } catch (error) {
    // Report known launch categories without dumping raw Chrome output.
    const message = error instanceof Error ? error.message : '';
    const reason = /Socket path too long|SingletonSocket/i.test(message) ? 'Chrome singleton socket failed' :
      /No usable sandbox|Failed to move to new namespace|SUID sandbox helper|namespace sandbox/i.test(message)
        ? 'Chrome sandbox initialization failed' : 'check executable and OS dependencies';
    throw new Error(`Cannot launch CHROME_PATH browser: ${reason}`);
  }
}

async function main() {
  if (!chrome) throw new Error('Set CHROME_PATH to an installed Chrome or Chromium executable');
  let lighthouse, puppeteer, pa11y, lighthouseVersion, pa11yVersion;
  try {
    lighthouse = await import(pathToFileURL(require.resolve('lighthouse')));
    puppeteer = require('puppeteer');
    pa11y = require('pa11y');
    lighthouseVersion = require('lighthouse/package.json').version;
    pa11yVersion = require('pa11y/package.json').version;
  } catch {
    throw new Error('Audit dependencies unavailable; run npm ci --prefix scripts/ui-quality --ignore-scripts');
  }
  const axe = await readFile(join(root, 'tests/vendor/axe-4.11.1.min.js'), 'utf8');
  if (createHash('sha256').update(axe).digest('hex') !== axeDigest) throw new Error('Vendored axe-core SHA-256 mismatch');
  let docs, wizard, browser;
  const scratch = await mkdtemp(join(root, 'tmp_rovodev_ui_quality_'));
  try {
    docs = await serveDocs();
    wizard = spawn(process.env.PYTHON ?? 'python3', ['-B', '-m', 'scripts.ui-quality.serve_wizard'], {
      cwd: scratch, env: {PATH: process.env.PATH, PYTHONPATH: root}, stdio: ['ignore', 'pipe', 'ignore'],
    });
    const {url: wizardUrl, token: wizardToken} = await wizardStartup(wizard);
    await checkWizardContract(wizardUrl, wizardToken);
    const origin = `http://127.0.0.1:${docs.address().port}`;
    const origins = new Set([origin, new URL(wizardUrl).origin]);
    const cases = [
      {name: 'landing', url: `${origin}/index.html`, primaryEntry: true},
      {name: 'guide', url: `${origin}/setup.html`, primaryEntry: true},
      {name: 'viewer/no-session', url: `${origin}/jobs.html`, primaryEntry: true},
      {name: 'ats-optimizer', url: `${origin}/ats-optimizer.html`, primaryEntry: true},
      {name: 'ats-optimizer/results', url: `${origin}/ats-optimizer.html`, atsResults: true},
      ...profilePanels.map((panel, index) => ({
        name: `profile/${index + 1}-${panel}`, url: `${origin}/profile.html`, panel, profileStep: index + 1,
        primaryEntry: index === 0,
        select: index ? `#setup-stepper [data-step="${index + 1}"]` : null,
      })),
      ...wizardPanels.map((panel, index) => ({
        name: `local-wizard/${panel}`, url: wizardUrl, wizardToken, panel, wizardStep: index + 1,
      })),
    ];
    browser = await launchAuditBrowser(puppeteer, scratch);
    const warmup = await browser.newPage();
    await warmup.goto('about:blank', {waitUntil: 'load'});
    await warmup.close();
    console.log(`UI quality audit: ${await browser.version()}, Lighthouse ${lighthouseVersion}, `
      + `Pa11y ${pa11yVersion}, axe-core 4.11.1`);
    let passed = 0;
    let parityFailures = 0;
    for (const dimensions of viewports) {
      for (const theme of themes) {
        const shellGroup = [];
        for (const state of cases) {
          const runState = state.primaryEntry ? {...state, shellGroup} : state;
          if (await auditCase({browser, state: runState, dimensions, theme, lighthouse, pa11y, axe, origins})) passed++;
        }
        const navHeights = shellGroup.map(item => item.navH);
        const mainWidths = shellGroup.map(item => item.mainW);
        const heroWidths = shellGroup.map(item => item.heroW);
        const heroBgs = new Set(shellGroup.map(item => item.heroBg));
        const tag = `${dimensions.width}x${dimensions.height} ${theme}`;
        if (shellGroup.length !== 5 || Math.max(...navHeights) - Math.min(...navHeights) > 2 ||
            Math.max(...mainWidths) - Math.min(...mainWidths) > 2 ||
            Math.max(...heroWidths) - Math.min(...heroWidths) > 2 || heroBgs.size !== 1) {
          parityFailures++;
          console.error(`FAIL cross-page shell parity (${tag}): ${JSON.stringify(shellGroup)}`);
        }
      }
    }
    const total = cases.length * viewports.length * themes.length;
    console.log(`UI quality audit: ${passed}/${total} cases passed. Automated evidence only, not WCAG conformance.`);
    if (passed !== total || parityFailures > 0) process.exitCode = 1;
  } finally {
    try {
      await browser?.close();
    } finally {
      wizard?.kill();
      docs?.close();
      docs?.closeAllConnections();
      await rm(scratch, {recursive: true, force: true});
    }
  }
}

await main().catch(error => {
  console.error(`UI quality audit blocked: ${error.message}`);
  process.exitCode = 1;
});
