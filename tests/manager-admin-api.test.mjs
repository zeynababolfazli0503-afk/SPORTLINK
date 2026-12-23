import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = process.cwd();

test('manager and admin API clients use canonical prefixes and never touch localStorage', () => {
  const mgrSrc = fs.readFileSync(path.join(ROOT, 'js/api/manager.js'), 'utf8');
  const admSrc = fs.readFileSync(path.join(ROOT, 'js/api/admin.js'), 'utf8');

  assert.match(mgrSrc, /\/api\/manager\/club\//);
  assert.match(mgrSrc, /\/api\/manager\/club\/analytics\//);
  assert.match(mgrSrc, /\/api\/manager\/club\/change-requests\//);
  assert.match(mgrSrc, /\/api\/manager\/club\/history\//);
  assert.match(mgrSrc, /X-CSRFToken/);
  assert.doesNotMatch(mgrSrc, /localStorage/);

  assert.match(admSrc, /\/api\/panel\/summary\//);
  assert.match(admSrc, /\/api\/panel\/sub-admins\//);
  assert.match(admSrc, /\/api\/panel\/management-requests\//);
  assert.match(admSrc, /\/api\/panel\/change-requests\//);
  assert.match(admSrc, /\/api\/panel\/activity-logs\//);
  assert.match(admSrc, /X-CSRFToken/);
  assert.doesNotMatch(admSrc, /localStorage/);
});

test('backend mode dashboards avoid fake analytics, hardcoded history, and default sub_admin permissions', () => {
  const mgrPage = fs.readFileSync(path.join(ROOT, 'js/pages/manager-dashboard.js'), 'utf8');
  const mgrStart = mgrPage.indexOf('function initBackendManagerDashboard');
  const mgrEnd = mgrPage.indexOf('function initDemoManagerDashboard');
  const backendMgrSection = mgrPage.slice(mgrStart, mgrEnd);
  assert.doesNotMatch(backendMgrSection, /ANALYTICS_SERIES/);
  assert.doesNotMatch(backendMgrSection, /eh-1/);
  assert.match(backendMgrSection, /fetchManagedClubHistory/);
  assert.match(backendMgrSection, /fetchManagedClubAnalytics/);

  const admPage = fs.readFileSync(path.join(ROOT, 'js/pages/admin-dashboard.js'), 'utf8');
  const admStart = admPage.indexOf('function initBackendAdminDashboard');
  const admEnd = admPage.indexOf('function initDemoAdminDashboard');
  const backendAdmSection = admPage.slice(admStart, admEnd);
  assert.match(backendAdmSection, /user\.adminPermissions/);
  assert.doesNotMatch(backendAdmSection, /\['clubs',\s*'reports',\s*'changes'\]/);
  assert.match(backendAdmSection, /fetchAdminSubAdmins/);
  assert.match(backendAdmSection, /fetchAdminActivityLogs/);
});
