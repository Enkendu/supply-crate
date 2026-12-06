// Tests for editor/js/api.js, the one place the page talks to the manager. Run with: npm test
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../../editor/js/api.js', import.meta.url), 'utf8');

/** The API module with a fake fetch that answers with reply(url, options). */
function loadApi(reply) {
  const calls = [];
  const fetch = async (url, opts) => {
    calls.push({ url, ...opts });
    return reply(url, opts);
  };
  const page = vm.createContext({ fetch, AbortController, setTimeout, clearTimeout });
  vm.runInContext(`${source}\nthis.api = { apiPath, apiGet, apiPost, apiPut, apiRequest, ApiError };`, page);
  return { ...page.api, calls };
}
const answer = (status, json) => ({
  ok: status < 400,
  status,
  json: async () => (json === undefined ? JSON.parse('<html>') : json),
});

test('apiPath encodes every part and builds the query', () => {
  const { apiPath } = loadApi();
  assert.equal(apiPath('servers'), 'api/servers');
  assert.equal(apiPath('servers', 'My Server/1', 'files'), 'api/servers/My%20Server%2F1/files');
  assert.equal(apiPath('workshop', { ids: '1,2', refresh: null, x: undefined, y: false }), 'api/workshop?ids=1%2C2');
  assert.equal(apiPath('gamedata', { rescan: 1, q: 'a&b' }), 'api/gamedata?rescan=1&q=a%26b');
  assert.equal(apiPath('mods', { ids: '' }), 'api/mods?ids=');
});

test('GET, POST and PUT send JSON and return the answer', async () => {
  const { apiGet, apiPost, apiPut, calls } = loadApi(() => answer(200, { ok: true }));
  assert.equal((await apiGet('api/a')).ok, true);
  await apiPost('api/b');
  await apiPost('api/c', { id: 'x' });
  await apiPut('api/d', { on: false });
  assert.deepEqual(
    calls.map((c) => [c.url, c.method, c.body, c.cache, c.headers['Content-Type']]),
    [
      ['api/a', 'GET', undefined, 'no-store', 'application/json'],
      ['api/b', 'POST', '{}', 'no-store', 'application/json'],
      ['api/c', 'POST', '{"id":"x"}', 'no-store', 'application/json'],
      ['api/d', 'PUT', '{"on":false}', 'no-store', 'application/json'],
    ],
  );
});

test('an error answer throws ApiError with the manager’s message, code and data', async () => {
  const { apiGet } = loadApi(() => answer(409, { error: 'Busy.', code: 'busy', job: 1 }));
  await assert.rejects(apiGet('api/x'), (err) => {
    assert.equal(err.name, 'ApiError');
    assert.equal(err.message, 'Busy.');
    assert.equal(err.status, 409);
    assert.equal(err.code, 'busy');
    assert.equal(err.data.job, 1);
    return true;
  });
});

test('an error page that is not JSON gives the status code', async () => {
  const { apiGet } = loadApi(() => answer(502));
  await assert.rejects(apiGet('api/x'), { message: 'HTTP 502' });
});

test('a request that takes too long is stopped with a clear message', async () => {
  const { apiRequest } = loadApi(
    (url, opts) =>
      new Promise((resolve, reject) => opts.signal.addEventListener('abort', () => reject(new Error('aborted')))),
  );
  await assert.rejects(apiRequest('api/slow', { timeoutMs: 20 }), {
    name: 'ApiError',
    message: 'The manager didn’t answer within 0 seconds.',
  });
});

test('a network error is passed on as it is', async () => {
  const { apiGet } = loadApi(() => {
    throw new TypeError('Failed to fetch');
  });
  await assert.rejects(apiGet('api/x'), { name: 'TypeError', message: 'Failed to fetch' });
});
