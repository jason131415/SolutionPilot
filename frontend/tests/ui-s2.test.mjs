import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';
async function load(relative) {
  const source = readFileSync(new URL(relative, import.meta.url), 'utf8');
  const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } });
  return import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`);
}
const { readProjectQuery, projectQueryHref, projectListPage, attentionProjects, projectRowAccess } = await load('../src/lib/project-list.ts');
const { authErrorMessage } = await load('../src/lib/auth-error-message.ts');
const row = (i, extra = {}) => ({ id: String(i).padStart(3, '0'), name: `项目${i}`, customer: i % 2 ? 'Acme 客户' : null, status: 'active', stage: 'solution', updated_at: new Date(Date.UTC(2026, 0, i + 1)).toISOString(), critical_risks: 0, open_clarifications: 0, ...extra });
const query = text => readProjectQuery(new URLSearchParams(text));
const projects = Array.from({ length: 41 }, (_, i) => row(i));
test('41 个项目分成 20/20/1，删除最后一页唯一项目后页码回退', () => {
  assert.equal(projectListPage(projects, query('')).rows.length, 20);
  assert.equal(projectListPage(projects, query('page=2')).rows.length, 20);
  assert.equal(projectListPage(projects, query('page=3')).rows.length, 1);
  const after = projectListPage(projects.slice(1), query('page=3'));
  assert.equal(after.page, 2); assert.equal(after.rows.length, 20);
});
test('客户搜索不区分大小写、空客户安全、组合条件与零结果', () => {
  const p = [...projects, row(99, { status: 'archived', stage: 'review' })];
  assert.equal(projectListPage(p, query('q=acme&status=archived&stage=review')).total, 1);
  assert.equal(projectListPage(p, query('q=不存在')).total, 0);
  assert.equal(projectListPage(p, query('q=不存在&page=8')).page, 1);
  assert.equal(projectListPage(p, query('q=%20%20')).total, 42);
});
test('排序稳定且不修改输入，关注排序按风险、澄清、时间并限 5 项', () => {
  assert.equal(projectListPage(projects, query('')).rows[0].id, '040');
  assert.equal(projectListPage(projects, query('sort=oldest')).rows[0].id, '000');
  assert.equal(projects[0].id, '000');
  const attention = attentionProjects([row(20), row(1, { critical_risks: 3 }), row(2, { critical_risks: 3, open_clarifications: 2 }), ...Array.from({length: 6}, (_,i) => row(i+30, {open_clarifications: 9}))]);
  assert.deepEqual(attention.slice(0, 2).map(p=>p.id), ['002','001']); assert.equal(attention.length,5);
});
test('非法 URL 参数安全回退，刷新/历史序列可无损还原', () => {
  for (const page of ['-1', 'NaN', '1.5', 'Infinity', '999999999999999999999']) assert.equal(query(`page=${page}`).page, 1);
  assert.equal(query('stage=toString&status=oops&sort=oops').stage, 'all');
  const first = projectQueryHref('keep=yes&page=3', { q: '客户 A&B', page: 1 });
  const second = projectQueryHref(first.split('?')[1], { page: 2 });
  assert.equal(query(first.split('?')[1]).q, '客户 A&B');
  assert.equal(query(second.split('?')[1]).page, 2);
  assert.equal(query(first.split('?')[1]).page, 1);
  assert.ok(second.includes('keep=yes'));
  assert.equal(query(projectQueryHref('', {q:'all'}).split('?')[1]).q, 'all');
});
test('未知角色和只读角色不得写入，编辑与删除权限区分', () => {
  for (const role of [null, undefined, 'viewer', 'unknown']) assert.deepEqual(projectRowAccess(role), {canEdit:false, canManage:false});
  assert.deepEqual(projectRowAccess('editor'), {canEdit:true, canManage:false});
  for (const role of ['owner','org_admin','superuser']) assert.deepEqual(projectRowAccess(role), {canEdit:true, canManage:true});
});
test('认证错误中文化且登录不泄露账号是否存在', () => {
  assert.equal(authErrorMessage(new Error('Incorrect email or password')), '邮箱或密码不正确，请重新输入。');
  assert.match(authErrorMessage(new Error('Invalid or expired reset token')), /重置凭证/);
  assert.match(authErrorMessage(new Error('HTTP 429')), /频繁/);
  assert.match(authErrorMessage(new Error('Failed to fetch')), /网络/);
  assert.match(authErrorMessage(new Error('HTTP 503')), /暂时不可用/);
  assert.equal(typeof authErrorMessage(new Error('toString')), 'string');
  assert.match(authErrorMessage(new Error('private stack dump')), /操作未成功/);
});
