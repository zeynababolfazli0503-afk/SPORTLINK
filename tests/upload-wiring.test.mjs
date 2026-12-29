import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

import {
  USER_API_ENDPOINTS,
  uploadUserAvatar,
  uploadPrivateAttachment,
  createUserReport,
  createUserManagementRequest,
} from '../js/api/user.js';
import {
  MANAGER_API_ENDPOINTS,
  uploadManagedClubImage,
} from '../js/api/manager.js';

const ROOT = process.cwd();

function withMockedBrowserAndFetch(handler, fn) {
  const originalFetch = globalThis.fetch;
  const originalDocument = globalThis.document;
  globalThis.document = { cookie: 'sportlink_csrftoken=csrf-upload-token' };
  globalThis.fetch = handler;
  return Promise.resolve()
    .then(fn)
    .finally(() => {
      globalThis.fetch = originalFetch;
      if (originalDocument === undefined) {
        delete globalThis.document;
      } else {
        globalThis.document = originalDocument;
      }
    });
}

test('user and manager upload helpers send FormData without forcing JSON Content-Type', async () => {
  const calls = [];
  await withMockedBrowserAndFetch(
    async (url, init) => {
      calls.push({ url, init });
      if (url === USER_API_ENDPOINTS.AVATAR) {
        return new Response(
          JSON.stringify({ detail: 'ok', user: { id: 'u1', avatar_url: 'https://cdn.example/a.png' } }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url === USER_API_ENDPOINTS.FILES_UPLOAD) {
        return new Response(
          JSON.stringify({ detail: 'ok', file: { id: 'file-uuid-1', purpose: 'report_evidence' } }),
          { status: 201, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url === MANAGER_API_ENDPOINTS.IMAGES) {
        return new Response(
          JSON.stringify({ detail: 'ok', image: { id: 'img-1', url: 'https://cdn.example/c.jpg' } }),
          { status: 201, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url === USER_API_ENDPOINTS.REPORTS) {
        return new Response(
          JSON.stringify({ detail: 'ok', report: { id: 'r1', evidence_file_id: 'file-uuid-1', evidence_name: 'proof.png' } }),
          { status: 201, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url === USER_API_ENDPOINTS.MANAGEMENT_REQUESTS) {
        return new Response(
          JSON.stringify({ detail: 'ok', request: { id: 'm1', document_file_id: 'file-uuid-2', document_name: 'doc.pdf' } }),
          { status: 201, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response('{}', { status: 404, headers: { 'content-type': 'application/json' } });
    },
    async () => {
      const avatarFile = new File([new Uint8Array([1, 2, 3])], 'avatar.png', { type: 'image/png' });
      await uploadUserAvatar(avatarFile);
      assert.equal(calls[0].init.method, 'POST');
      assert.equal(calls[0].init.body instanceof FormData, true);
      assert.equal(calls[0].init.headers['X-CSRFToken'], 'csrf-upload-token');
      assert.equal(calls[0].init.headers['Content-Type'], undefined);

      const evFile = new File([new Uint8Array([4, 5])], 'proof.png', { type: 'image/png' });
      const evRes = await uploadPrivateAttachment(evFile, 'report_evidence');
      assert.equal(evRes.file.id, 'file-uuid-1');
      assert.equal(calls[1].init.body.get('purpose'), 'report_evidence');

      const clubImg = new File([new Uint8Array([6, 7])], 'club.jpg', { type: 'image/jpeg' });
      const imgRes = await uploadManagedClubImage(clubImg, { altText: 'سالن اصلی', isPrimary: true });
      assert.equal(imgRes.image.id, 'img-1');
      assert.equal(calls[2].init.body.get('is_primary'), 'true');
      assert.equal(calls[2].init.headers['Content-Type'], undefined);

      const repRes = await createUserReport({
        clubId: 'c1',
        category: 'invalid_info',
        description: 'توضیح کامل گزارش',
        evidenceFileId: 'file-uuid-1',
      });
      assert.equal(repRes.report.evidenceFileId, 'file-uuid-1');
      assert.equal(JSON.parse(calls[3].init.body).evidence_file_id, 'file-uuid-1');

      const mrRes = await createUserManagementRequest({
        clubId: 'c1',
        firstName: 'علی',
        lastName: 'رضایی',
        mobile: '09151234567',
        clubName: 'باشگاه تست',
        documentFileId: 'file-uuid-2',
      });
      assert.equal(mrRes.request.documentFileId, 'file-uuid-2');
      assert.equal(JSON.parse(calls[4].init.body).document_file_id, 'file-uuid-2');
    },
  );
});

test('admin services expose attachment IDs and /admin/ uses authorized file access safely', () => {
  const adminServices = fs.readFileSync(path.join(ROOT, 'backend/apps/core/admin_services.py'), 'utf8');
  assert.match(adminServices, /mr\.document_file_id/);
  assert.match(adminServices, /"document_file_id":/);
  assert.match(adminServices, /r\.evidence_file_id/);
  assert.match(adminServices, /"evidence_file_id":/);

  const adminApi = fs.readFileSync(path.join(ROOT, 'admin/js/api.js'), 'utf8');
  assert.match(adminApi, /\/api\/files\/\$\{encodeURIComponent\(fileId\)\}\/access\//);

  const appsView = fs.readFileSync(path.join(ROOT, 'admin/js/views/applications.js'), 'utf8');
  assert.match(appsView, /AdminApi\.getFileAccess/);
  assert.match(appsView, /safeUrl/);
  assert.match(appsView, /rel="noopener noreferrer"/);
  assert.doesNotMatch(appsView, /window\.open\s*\(/);
});

test('header routes super_admin to /admin/ and preserves sub_admin panel link', () => {
  const headerSrc = fs.readFileSync(path.join(ROOT, 'js/components/header.js'), 'utf8');
  assert.match(headerSrc, /user\.role === 'super_admin'/);
  assert.match(headerSrc, /href="\/admin\/"/);
  assert.match(headerSrc, /href="\/pages\/admin-dashboard\.html"/);
});

test('VPS deploy templates exist and gitignore stray line is cleaned', () => {
  const nginx = fs.readFileSync(path.join(ROOT, 'deploy/nginx-sportlink.conf.example'), 'utf8');
  assert.match(nginx, /X-Forwarded-Proto \$scheme/);
  assert.match(nginx, /client_max_body_size 12m/);
  assert.match(nginx, /location \/admin\//);
  assert.match(nginx, /location \/api\//);

  const unit = fs.readFileSync(path.join(ROOT, 'deploy/sportlink-gunicorn.service.example'), 'utf8');
  assert.match(unit, /config\.wsgi:application/);
  assert.match(unit, /NoNewPrivileges=true/);

  const guide = fs.readFileSync(path.join(ROOT, 'deploy/DEPLOY_VPS.md'), 'utf8');
  assert.match(guide, /VITE_USE_API_CLUBS=true npm run build/);
  assert.match(guide, /npm run db:seed:dev/);

  const gitignore = fs.readFileSync(path.join(ROOT, '.gitignore'), 'utf8');
  assert.doesNotMatch(gitignore, /-files --others --exclude-standard/);
});
