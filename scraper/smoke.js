'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const BW_DAY_MAX = 12;         // B級ウォッチ「勝負候補」の通知は1日12件まで（多すぎると見なくなるため）
const TOBU_TH = 0.35;          // 1号艇が飛ぶ確率の基準（11/5〜11の982Rで、35%以上は実際に46%が飛んだ）
const APP_URL = 'https://nextroad11.github.io/teiyomi/';

const [dataDir, plainDir, outFile, ...dates] = process.argv.slice(2);
const dateArg = dates[0];
const jst = new Date(Date.now() + 9 * 3600e3);
const today = dateArg || jst.toISOString().slice(0, 10).replace(/-/g, '');
const nowMin = jst.getUTCHours() * 60 + jst.getUTCMinutes();

// ---- ブラウザの代わり（画面は描かない。計算だけ使う）
function stub() {
  const f = function () { return P; };
  const P = new Proxy(f, {
    get(t, k) {
      if (k === Symbol.toPrimitive) return () => '';
      if (k === Symbol.iterator) return function* () {};
      if (k === 'then') return undefined;
      if (k === 'length') return 0;
      if (k === 'value' || k === 'textContent' || k === 'innerHTML') return '';
      if (k === 'dataset') return {};
      if (k === 'style') return { setProperty() {}, removeProperty() {}, getPropertyValue() { return ''; } };
      if (k === 'offsetHeight' || k === 'offsetWidth' || k === 'scrollWidth') return 0;
      if (k === 'classList') return { add() {}, remove() {}, toggle() {}, contains() { return false; } };
      return P;
    },
    apply() { return P; },
    set() { return true; },
  });
  return P;
}
const store = new Map();
const readJSON = f => JSON.parse(fs.readFileSync(f, 'utf8'));
function fakeFetch(url) {
  const u = String(url).split('?')[0];
  const name = u.includes('/data/') ? u.split('/data/')[1] : u.split('/').pop();
  let file = null;
  if (name.startsWith('enc/')) file = null;                                   // 平文で渡すので鍵つきは「無い」ことにする
  else if (['model.json', 'stats.json', 'report.json'].includes(name)) file = path.join(plainDir, name);
  else file = path.join(dataDir, name);
  if (!file || !fs.existsSync(file)) return Promise.resolve({ ok: false, status: 404, json: async () => ({}) });
  const body = fs.readFileSync(file, 'utf8');
  return Promise.resolve({ ok: true, status: 200, json: async () => JSON.parse(body), text: async () => body });
}
const document = {
  querySelector: () => stub(), querySelectorAll: () => [], getElementById: () => stub(),
  addEventListener() {}, createElement: () => stub(), body: stub(), documentElement: stub(),
};
const ctx = {
  document, window: null, navigator: { clipboard: { writeText: async () => {} } },
  localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k) },
  fetch: fakeFetch, setInterval: () => 0, clearInterval() {}, setTimeout, clearTimeout,
  console, crypto: require('crypto').webcrypto, TextEncoder, TextDecoder,
  atob: s => Buffer.from(s, 'base64').toString('binary'), btoa: s => Buffer.from(s, 'binary').toString('base64'),
  matchMedia: () => ({ matches: false, addEventListener() {} }), location: { search: '', hash: '' }, history: { replaceState() {} },
  alert() {}, Intl, Date, Math, JSON,
};
ctx.window = ctx;
vm.createContext(ctx);
// 画面を描く処理で失敗しても、計算（analyze）は使えるので止めない
process.on('unhandledRejection', e => console.log('（画面処理のエラーは無視）', String(e && e.message || e)));
const html = fs.readFileSync(path.join(__dirname, '..', 'docs', 'index.html'), 'utf8');
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
vm.runInContext(scripts[scripts.length - 1], ctx, { filename: 'index.html' });




// 画面の描画を全部一度通して、エラーが出ないかを確かめる（12/11 見張りの仕組み）。予想の中身はログに出さない
(async () => {
  for (let i = 0; i < 80; i++) {
    if (vm.runInContext('typeof MODEL!=="undefined"&&typeof STATS!=="undefined"&&STATS!==null', ctx)) break;
    await new Promise(r => setTimeout(r, 100));
  }
  let err = 0, run = 0;
  const E = {};
  for (const d of dates) {
    const f = path.join(dataDir, d + '.json');
    if (!fs.existsSync(f)) continue;
    ctx.__races = readJSON(f).races || []; ctx.__d = d;
    await vm.runInContext('(async()=>{dateSel=__d;races=__races;ODDS={date:null,races:{}};await loadOdds(true);ANA_PICK={date:null};})()', ctx);
    const views = ['renderTobu("ana")', 'renderTobu("toku")', 'renderNigeList()', 'renderYoso()', 'renderPerson("ike")', 'renderPerson("kin")', 'renderMan()', 'renderRec()', 'renderTk()', 'renderOdds()', 'renderTable()', 'renderCalc()'];
    for (const v of views) { run++; try { vm.runInContext(v, ctx); } catch (e) { err++; const k = v + ': ' + String(e && e.message || e).slice(0, 120); E[k] = (E[k] || 0) + 1; } }
    const ids = vm.runInContext('races.filter(r=>!r.cancel).map(r=>r.id)', ctx);
    for (const id of ids.filter((_, i) => i % 7 === 0)) {
      ctx.__id = id;
      for (const v of ['renderSelf(false)', 'renderSelf(true)', 'summaryHtml(R,A(R),resultOf(R))', 'headHtml(R,A(R))', 'tobiTopHtml(R,A(R),false)', 'tobiTopHtml(R,A(R),true)', 'nigeRecHtml(R,A(R))', 'planHtml(A(R),resultOf(R))', 'commentary(R,A(R))']) {
        run++;
        try { vm.runInContext(`(()=>{const R=races.find(x=>x.id===__id);raceId=R.id;jcdSel=R.jcd;return ${v};})()`, ctx); }
        catch (e) { err++; const k = v + ': ' + String(e && e.message || e).slice(0, 120); E[k] = (E[k] || 0) + 1; }
      }
    }
    console.log(d, '描画', run, '回・エラー', err);
  }
  for (const k in E) console.log('エラー', E[k], '回 |', k);
  fs.writeFileSync(outFile, JSON.stringify({run, err, E}));
  console.log('合計 描画', run, 'エラー', err);
  process.exit(0);
})();
