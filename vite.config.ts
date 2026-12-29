import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'node:url';
import { defineConfig, loadEnv } from 'vite';

const projectDir = path.dirname(fileURLToPath(import.meta.url));

function getHtmlInputs() {
  const inputs: Record<string, string> = {
    main: path.resolve(projectDir, 'index.html'),
  };
  const adminEntry = path.resolve(projectDir, 'admin/index.html');
  if (fs.existsSync(adminEntry)) {
    inputs.admin = adminEntry;
  }
  const pagesDir = path.resolve(projectDir, 'pages');
  if (fs.existsSync(pagesDir)) {
    for (const file of fs.readdirSync(pagesDir)) {
      if (file.endsWith('.html')) {
        const name = file.replace(/\.html$/, '');
        inputs[`page_${name}`] = path.resolve(pagesDir, file);
      }
    }
  }
  return inputs;
}

function resolveApiProxyTarget(rawValue: string | undefined): string {
  const candidate = rawValue?.trim() || '';
  if (!candidate) return '';
  try {
    const parsed = new URL(candidate);
    if (
      (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') ||
      !parsed.hostname ||
      parsed.hostname.endsWith('.invalid')
    ) {
      throw new Error('unsupported_target');
    }
    return candidate;
  } catch {
    console.warn(
      '[SPORTLINK Vite] Ignoring invalid VITE_API_PROXY_TARGET (expected a full http:// or https:// URL). Falling back to local dev API stub.'
    );
    return '';
  }
}

export default defineConfig(({ mode }) => {
  const fileEnv = loadEnv(mode, projectDir, '');
  const apiProxyTarget = resolveApiProxyTarget(
    process.env.VITE_API_PROXY_TARGET ?? fileEnv.VITE_API_PROXY_TARGET
  );
  const disableHmr = (process.env.DISABLE_HMR ?? fileEnv.DISABLE_HMR) === 'true';

  return {
    appType: 'mpa',
    plugins: [
      {
        name: 'sportlink-mpa-fallback',
        transformIndexHtml(html) {
          if (html.includes('href="/favicon.ico"')) return html;
          return html.replace(/<head>/i, `<head>
    <link rel="icon" type="image/png" sizes="16x16" href="/favicon-16.png" />
    <link rel="icon" type="image/png" sizes="32x32" href="/favicon-32.png" />
    <link rel="icon" type="image/png" sizes="48x48" href="/favicon-48.png" />
    <link rel="icon" type="image/png" sizes="64x64" href="/favicon-64.png" />
    <link rel="icon" type="image/png" sizes="192x192" href="/favicon-192.png" />
    <link rel="icon" type="image/png" sizes="512x512" href="/favicon-512.png" />
    <link rel="icon" type="image/x-icon" href="/favicon.ico" />
    <link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png" />
    <link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon-precomposed.png" />`);
        },
        configureServer(server) {
          server.middlewares.use(async (req, res, next) => {
            const urlPath = (req.url || '/').split('?')[0];

            // When no valid Django backend proxy target is configured, respond cleanly
            // to auth session/csrf/logout probes so the frontend MVP uses its
            // built-in LocalStorage demo mode without proxy errors.
            if (!apiProxyTarget && urlPath.startsWith('/api/')) {
              res.setHeader('Content-Type', 'application/json; charset=utf-8');
              res.setHeader('X-Sportlink-Dev-Stub', '1');
              if (urlPath === '/api/auth/session/' || urlPath === '/api/auth/session') {
                res.statusCode = 200;
                res.end(JSON.stringify({ authenticated: false, user: null }));
                return;
              }
              if (urlPath === '/api/auth/csrf/' || urlPath === '/api/auth/csrf') {
                res.setHeader('Set-Cookie', 'sportlink_csrftoken=dev-local-stub; Path=/; SameSite=Lax');
                res.statusCode = 200;
                res.end(JSON.stringify({ ok: true }));
                return;
              }
              if (urlPath === '/api/auth/logout/' || urlPath === '/api/auth/logout') {
                res.statusCode = 200;
                res.end(JSON.stringify({ detail: 'خروج با موفقیت انجام شد.' }));
                return;
              }
              res.statusCode = 503;
              res.end(
                JSON.stringify({
                  code: 'backend_unavailable',
                  detail: 'بک‌اند Django در این محیط متصل نیست. از ورود سریع آزمایشی استفاده کنید.',
                })
              );
              return;
            }

            const sendNotFound = async () => {
              try {
                const pagePath = path.resolve(projectDir, 'pages/404.html');
                const pageHtml = await fs.promises.readFile(pagePath, 'utf8');
                const html = await server.transformIndexHtml(req.url || '/pages/404.html', pageHtml);
                res.statusCode = 404;
                res.setHeader('Content-Type', 'text/html; charset=utf-8');
                res.end(html);
              } catch (error) {
                next(error);
              }
            };
            const adminDir = path.resolve(projectDir, 'admin');
            if (urlPath === '/admin') {
              res.statusCode = 302;
              res.setHeader('Location', '/admin/');
              res.end();
              return;
            }
            if (urlPath === '/admin/' || urlPath === '/admin/index.html') {
              req.url = '/admin/index.html';
              next();
              return;
            }
            if (urlPath.startsWith('/admin/')) {
              let decodedAdminPath = urlPath;
              try {
                decodedAdminPath = decodeURIComponent(urlPath);
              } catch {
                await sendNotFound();
                return;
              }
              const target = path.resolve(projectDir, decodedAdminPath.slice(1));
              if (target.startsWith(adminDir + path.sep) && fs.existsSync(target) && fs.statSync(target).isFile()) {
                next();
                return;
              }
              await sendNotFound();
              return;
            }

            const pagesDir = path.resolve(projectDir, 'pages');
            if (
              urlPath !== '/' &&
              !urlPath.startsWith('/@') &&
              !urlPath.startsWith('/node_modules') &&
              !urlPath.startsWith('/css/') &&
              !urlPath.startsWith('/js/') &&
              !urlPath.startsWith('/src/') &&
              !urlPath.startsWith('/assets/') &&
              !urlPath.startsWith('/pages/') &&
              !urlPath.startsWith('/admin/') &&
              !urlPath.startsWith('/api/') &&
              !path.extname(urlPath)
            ) {
              const relPage = `${urlPath.replace(/^\/+/, '')}.html`;
              const candidate = path.resolve(pagesDir, relPage);
              if (candidate.startsWith(pagesDir + path.sep) && fs.existsSync(candidate)) {
                req.url = `/pages/${relPage}`;
              } else {
                await sendNotFound();
                return;
              }
            } else if (urlPath.startsWith('/pages/') && urlPath.endsWith('.html')) {
              const target = path.resolve(projectDir, urlPath.slice(1));
              if (!target.startsWith(pagesDir + path.sep) || !fs.existsSync(target)) {
                await sendNotFound();
                return;
              }
            }
            next();
          });
        },
      },
      {
        name: 'copy-unbundled-src-assets',
        apply: 'build',
        closeBundle(error?: Error): void {
          if (error) return;
          const distDir = path.resolve(projectDir, 'dist');
          const srcAssets = path.resolve(projectDir, 'src/assets');
          const distAssets = path.resolve(distDir, 'src/assets');
          if (fs.existsSync(distDir) && fs.existsSync(srcAssets)) {
            fs.cpSync(srcAssets, distAssets, { recursive: true, force: true });
          }
        },
      },
    ],
    build: {
      rollupOptions: {
        input: getHtmlInputs(),
      },
    },
    resolve: {
      alias: {
        '@': projectDir,
      },
    },
    server: {
      host: '0.0.0.0',
      port: 3000,
      allowedHosts: true,
      hmr: !disableHmr,
      watch: disableHmr ? null : {},
      ...(apiProxyTarget
        ? {
            proxy: {
              '/api': {
                target: apiProxyTarget,
                changeOrigin: true,
              },
            },
          }
        : {}),
    },
  };
});
