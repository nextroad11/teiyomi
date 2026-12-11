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
    set(t, k, v) { if (k === 'innerHTML' || k === 'outerHTML') CAP.push(String(v)); return true; },
  });
  return P;
}
const store = new Map();
const CAP = [];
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





// 12/11 殿「表示ミスすんな」：補正を大きく変えて全画面を2回描き、変わらない「％」＝補正が効いていない数字を洗い出す。
// 出力は前後の文字（数字は#に置き換え）と件数だけ。予想の数字そのものは出さない（さらに封をする）
const strip = h => h.replace(/<style[\s\S]*?<\/style>/g, '').replace(/<[^>]+>/g, ' ').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ');
function toks(h) { const t = strip(h), out = []; const re = /(\d+(?:\.\d+)?)%/g; let m;
  while ((m = re.exec(t))) { const pre = t.slice(Math.max(0, m.index - 28), m.index).replace(/\d+(?:[.,]\d+)*/g, 'N'); const post = t.slice(m.index + m[0].length, m.index + m[0].length + 10).replace(/\d+(?:[.,]\d+)*/g, 'N'); out.push({ v: m[1], c: pre + '〔%〕' + post }); }
  return out; }
async function pass(dates, mut) {
  vm.runInContext(mut ? 'CAL3.a=0.35;CAL3.b=[0,1.0,0.6,0.3,0,-0.3];CAL3.g=[0,0.5,0.25,0,-0.25,-0.5];' : 'CAL3.a=0.7216;CAL3.b=[0,-0.4727,-0.6576,-0.8081,-0.9434,-1.0784];CAL3.g=[0,-0.1032,-0.1728,-0.269,-0.3921,-0.4944];', ctx);
  const R = {};
  for (const d of dates) {
    const f = path.join(dataDir, d + '.json'); if (!fs.existsSync(f)) continue;
    ctx.__races = readJSON(f).races || []; ctx.__d = d;
    await vm.runInContext('(async()=>{dateSel=__d;races=__races;ODDS={date:null,races:{}};await loadOdds(true);cache.clear();for(const o of [KIN_CACHE,IKE_ANA_CACHE,AIANA_CACHE])for(const k in o)delete o[k];ANA_PICK={date:null};})()', ctx);
    const views = ['renderYoso()', 'renderPerson("ike")', 'renderPerson("kin")', 'renderOdds()', 'renderTable()', 'renderCalc()', 'renderSelf(false)', 'renderSelf(true)'];
    for (const v of ['renderTobu("ana")', 'renderTobu("toku")', 'renderNigeList()', 'renderMan()', 'renderRec()', 'renderTk()']) { CAP.length = 0; try { vm.runInContext(v, ctx); } catch (e) {} R[d + '|day|' + v] = CAP.join('\n'); }
    const ids = vm.runInContext('races.filter(r=>!r.cancel).map(r=>r.id)', ctx).filter((_, i) => i % 3 === 0);
    for (const id of ids) {
      ctx.__id = id;
      vm.runInContext('(()=>{const R=races.find(x=>x.id===__id);raceId=R.id;jcdSel=R.jcd;})()', ctx);
      for (const v of views) { CAP.length = 0; try { vm.runInContext(v, ctx); } catch (e) {} R[d + '|' + id + '|' + v] = CAP.join('\n'); }
      for (const v of ['summaryHtml(R,A(R),resultOf(R))', 'headHtml(R,A(R))', 'tobiTopHtml(R,A(R),false)', 'tobiTopHtml(R,A(R),true)', 'nigeRecHtml(R,A(R))', 'planHtml(A(R),resultOf(R))', 'commentary(R,A(R))', 'raceHead(R,A(R))', 'formHtml(A(R))', 'shobuHtml(R,A(R),resultOf(R))', 'changeHtml(R,A(R))', 'courseHtml(R,A(R))', 'oriHtml(R,A(R))']) {
        let out = ''; try { out = String(vm.runInContext(`(()=>{const R=races.find(x=>x.id===__id);return ${v};})()`, ctx) || ''); } catch (e) { out = 'ERR ' + String(e && e.message || e).slice(0, 80); }
        R[d + '|' + id + '|' + v] = out; }
    }
  }
  return R;
}
(async () => {
  for (let i = 0; i < 80; i++) { if (vm.runInContext('typeof MODEL!=="undefined"&&typeof STATS!=="undefined"&&STATS!==null', ctx)) break; await new Promise(r => setTimeout(r, 100)); }
  const A0 = await pass(dates, false), A1 = await pass(dates, true);
  const agg = {}, errs = {}; let pages = 0, mism = 0, unm = 0;
  for (const k in A0) { pages++;
    const v = k.split('|')[2]; if (A0[k].startsWith('ERR')) { errs[v + ' ' + A0[k].slice(0, 90)] = (errs[v + ' ' + A0[k].slice(0, 90)] || 0) + 1; }
    const t0 = toks(A0[k]), t1 = toks(A1[k] || '');
    if (t0.length !== t1.length) { mism++; }
    // 前後の文字が同じ「％」どうしを順番を保って対応させる（数が違うページも取りこぼさない）
    const n0 = t0.length, n1 = t1.length, L = Array.from({ length: n0 + 1 }, () => new Int32Array(n1 + 1));
    for (let i = n0 - 1; i >= 0; i--) for (let j = n1 - 1; j >= 0; j--) L[i][j] = t0[i].c === t1[j].c ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const r0 = [], r1 = [];
    let i = 0, j = 0; while (i < n0 && j < n1) { if (t0[i].c === t1[j].c) { const key = v + ' ｜ ' + t0[i].c; const g = agg[key] || (agg[key] = [0, 0]); g[1]++; if (t0[i].v === t1[j].v) g[0]++; i++; j++; } else if (L[i + 1][j] >= L[i][j + 1]) { r0.push(t0[i]); i++; } else { r1.push(t1[j]); j++; } }
    while (i < n0) r0.push(t0[i++]); while (j < n1) r1.push(t1[j++]);
    // 残りは、すぐ前の言葉（数字を除いた12文字）が同じものどうしを順に対応させる。それでも残るものは数える
    const lab = x => x.c.split('〔%〕')[0].replace(/[N%.,\s]/g, '').slice(-12), used = new Set();
    for (const x of r0) { const y = r1.findIndex((z, q) => !used.has(q) && lab(z) === lab(x)); if (y < 0) { unm++; continue; } used.add(y);
      const key = v + ' ｜ [前の言葉] ' + lab(x); const g = agg[key] || (agg[key] = [0, 0]); g[1]++; if (x.v === r1[y].v) g[0]++; } }
  fs.writeFileSync(outFile, JSON.stringify({ pages, mism, unm, errs, agg }));
  console.log('ページ', pages, '数の食い違い', mism);
  process.exit(0);
})();
