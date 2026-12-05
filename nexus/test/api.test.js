'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { createServer, openStore, dirSource, workerTick, startUtc } = require('../server');

const TOKEN = 'test-token-' + Math.random().toString(36).slice(2);
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'nexus-'));
const dataDir = path.join(tmp, 'data'); fs.mkdirSync(dataDir);
// 結果の出た1レースと、まだ締切前の1レース
fs.writeFileSync(path.join(dataDir, '20261204.json'), JSON.stringify({ date: '20261204', updated: '2026-12-04T13:00:00+09:00', races: [
  { id: '20261204-08-11', date: '20261204', jcd: 8, venue: '常滑', rno: 11, deadline: '15:25', boats: [], result: { order: '3-1-4', payout: 8900 } },
  { id: '20261204-08-12', date: '20261204', jcd: 8, venue: '常滑', rno: 12, deadline: '16:00', boats: [], result: { order: '1-2-3', payout: 600 } },
] }));
const storeFile = path.join(tmp, 'store.jsonl');
const store = openStore(storeFile);
const base = { date: '2026-12-04', venue: '常滑', bet_type: '3連単', confidence: 20, factors: ['x'], model_version: 'teiyomi-app165-modeltest', note: 'n', disclaimer: 'd' };
store.add({ ...base, id: '20261204-08-11-toku', race: 11, start_time: startUtc('20261204', '15:25'), picks: ['3-1-4', '3-1-2'], created_at: '2026-12-04T06:21:00.000Z' });
store.add({ ...base, id: '20261204-08-12-ai', race: 12, start_time: startUtc('20261204', '16:00'), picks: ['1-3-2'], created_at: '2026-12-04T06:56:00.000Z' });

let server, url;
test.before(async () => {
  server = createServer({ token: TOKEN, source: dirSource(dataDir), store, engine: { ready: true, modelVersion: 'teiyomi-app165-modeltest' } });
  await new Promise(r => server.listen(0, r)); url = `http://127.0.0.1:${server.address().port}`;
});
test.after(() => server.close());
const get = (p, tok = TOKEN, method = 'GET') => fetch(url + p, { method, headers: tok ? { Authorization: `Bearer ${tok}` } : {} }).then(async r => ({ status: r.status, ct: r.headers.get('content-type'), body: await r.json() }));
const isErr = b => b && b.error && typeof b.error.code === 'string' && typeof b.error.message === 'string';
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{3})?Z$/;

for (const p of ['/nexus/v1/status', '/nexus/v1/predictions?date=2026-12-04', '/nexus/v1/results?from=2026-12-01&to=2026-12-04', '/nexus/v1/meta']) {
  test(`トークンなし → 401 ${p}`, async () => { const r = await get(p, null); assert.equal(r.status, 401); assert.ok(isErr(r.body)); });
  test(`トークン違い → 401 ${p}`, async () => { const r = await get(p, TOKEN + 'x'); assert.equal(r.status, 401); assert.ok(isErr(r.body)); });
}
test('Bearer 以外の形 → 401', async () => { const r = await fetch(url + '/nexus/v1/status', { headers: { Authorization: TOKEN } }); assert.equal(r.status, 401); });

test('status の形', async () => {
  const r = await get('/nexus/v1/status'); assert.equal(r.status, 200); assert.match(r.ct, /application\/json; charset=utf-8/);
  assert.equal(r.body.app, 'teiyomi'); assert.equal(typeof r.body.version, 'string'); assert.ok(['ok', 'degraded', 'down'].includes(r.body.status)); assert.match(r.body.updated_at, ISO);
});
test('predictions の形', async () => {
  const r = await get('/nexus/v1/predictions?date=2026-12-04'); assert.equal(r.status, 200); assert.ok(Array.isArray(r.body)); assert.equal(r.body.length, 2);
  for (const x of r.body) {
    for (const k of ['id', 'date', 'venue', 'race', 'start_time', 'bet_type', 'picks', 'confidence', 'model_version', 'created_at', 'note', 'disclaimer']) assert.ok(k in x, k);
    assert.equal(x.date, '2026-12-04'); assert.ok(Number.isInteger(x.race)); assert.match(x.start_time, ISO); assert.match(x.created_at, ISO);
    assert.ok(Array.isArray(x.picks) && x.picks.every(s => typeof s === 'string')); assert.ok(x.confidence >= 0 && x.confidence <= 100);
    assert.ok(Date.parse(x.created_at) < Date.parse(x.start_time), '予想は発走前に作られている');
    assert.ok(!/必ず|絶対|儲かる/.test(x.note + x.disclaimer));
  }
});
test('該当なしの日付 → 空の配列', async () => { const r = await get('/nexus/v1/predictions?date=2025-01-01'); assert.equal(r.status, 200); assert.deepEqual(r.body, []); });
test('results の形と的中', async () => {
  const r = await get('/nexus/v1/results?from=2026-12-01&to=2026-12-04'); assert.equal(r.status, 200); assert.equal(r.body.length, 2);
  const a = r.body.find(x => x.id === '20261204-08-11-toku'), b = r.body.find(x => x.id === '20261204-08-12-ai');
  assert.deepEqual(a, { id: '20261204-08-11-toku', result: '3-1-4', hit: true, payout_per_100_yen: 8900 });
  assert.equal(b.hit, false); assert.ok(Number.isInteger(b.payout_per_100_yen));
});
test('該当なしの期間 → 空の配列', async () => { const r = await get('/nexus/v1/results?from=2025-01-01&to=2025-01-31'); assert.equal(r.status, 200); assert.deepEqual(r.body, []); });
test('meta の形', async () => {
  const r = await get('/nexus/v1/meta'); assert.equal(r.status, 200);
  for (const k of ['app', 'sport', 'venues', 'method', 'data_sources', 'disclaimer']) assert.ok(k in r.body, k);
  assert.equal(r.body.venues.length, 24);
});
test('日付の形が違う → 400（エラーの形）', async () => {
  for (const p of ['/nexus/v1/predictions?date=20261204', '/nexus/v1/predictions', '/nexus/v1/results?from=2026-12-05&to=2026-12-01', '/nexus/v1/predictions?date=2026-02-30']) { const r = await get(p); assert.equal(r.status, 400, p); assert.ok(isErr(r.body)); }
});
test('GET 以外 → 405（読み取り専用）', async () => { const r = await get('/nexus/v1/status', TOKEN, 'POST'); assert.equal(r.status, 405); assert.ok(isErr(r.body)); });
test('ない口 → 404', async () => { const r = await get('/nexus/v1/buy'); assert.equal(r.status, 404); assert.ok(isErr(r.body)); });

test('予想は締切の4分前から作り、後から書き換えない・締切後は作らない', async () => {
  const day = '20261204', d = JSON.parse(fs.readFileSync(path.join(dataDir, day + '.json')));
  d.races = [{ id: '20261204-01-01', jcd: 1, venue: '桐生', rno: 1, deadline: '10:00', boats: [] }, { id: '20261204-01-02', jcd: 1, venue: '桐生', rno: 2, deadline: '10:30', boats: [] }];
  const dd = path.join(tmp, 'data2'); fs.mkdirSync(dd); fs.writeFileSync(path.join(dd, day + '.json'), JSON.stringify(d));
  const st = openStore(path.join(tmp, 's2.jsonl')); let calls = 0;
  const engine = { ready: true, modelVersion: 'v-test', predictDay: async (dy, races, f) => { calls++; return races.filter(f).map(r => ({ id: r.id, exhib: true, kinds: [{ kind: 'ai', keys: ['1-2-3'], p: 0.31 }] })); } };
  const at = Date.parse(startUtc(day, '10:00')) - 3 * 60000;   // 1R の締切3分前
  const n1 = await workerTick({ engine, store: st, source: dirSource(dd), now: at });
  assert.equal(n1, 1); assert.ok(st.has('20261204-01-01-ai')); assert.ok(!st.has('20261204-01-02-ai'));
  const first = st.byDate('2026-12-04')[0];
  engine.predictDay = async (dy, races, f) => races.filter(f).map(r => ({ id: r.id, exhib: true, kinds: [{ kind: 'ai', keys: ['6-5-4'], p: 0.5 }] }));
  await workerTick({ engine, store: st, source: dirSource(dd), now: at + 60000 });
  assert.deepEqual(st.byDate('2026-12-04')[0], first, '書き換えない');
  const reopened = openStore(path.join(tmp, 's2.jsonl')); assert.deepEqual(reopened.byDate('2026-12-04')[0].picks, ['1-2-3']);
  const n3 = await workerTick({ engine, store: st, source: dirSource(dd), now: Date.parse(startUtc(day, '10:30')) + 1000 });
  assert.equal(n3, 0, '締切後は作らない');
});
test('秘密をレスポンスに出さない', async () => {
  for (const p of ['/nexus/v1/status', '/nexus/v1/meta', '/nexus/v1/predictions?date=2026-12-04']) { const r = await get(p); assert.ok(!JSON.stringify(r.body).includes(TOKEN)); }
});

test('エンジンは合言葉なしでも起動し、予想は作らない（ready=false）', async () => {
  const { createEngine } = require('../engine');
  const e = await createEngine({ source: dirSource(dataDir), appPass: '' });
  assert.equal(e.ready, false); assert.match(e.modelVersion, /^teiyomi-app\d+-modelnone$/);
  const n = await workerTick({ engine: e, store: openStore(path.join(tmp, 's3.jsonl')), source: dirSource(dataDir) });
  assert.equal(n, 0);
});
test('暗号の形（アプリと同じ PBKDF2-SHA256・AES-256-GCM）で開ける', () => {
  const crypto = require('crypto'); const { decryptBox } = require('../engine');
  const key = crypto.pbkdf2Sync('pass', 'teiyomi-v1', 310000, 32, 'sha256'), iv = crypto.randomBytes(12);
  const c = crypto.createCipheriv('aes-256-gcm', key, iv); const ct = Buffer.concat([c.update('{"a":1}'), c.final(), c.getAuthTag()]);
  assert.equal(decryptBox(' pass ', { iv: iv.toString('base64'), ct: ct.toString('base64') }), '{"a":1}');
});
