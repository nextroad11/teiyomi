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

// 一時的な確かめ（12/19 殿「穴レース予想が当たっているか結果の下にいくらになったか書いて」）：穴レースの一覧の各カードに出る
// 「穴予想（AI）：的中／外れ／見送り」の文を取り出す。中身は封をしてから出す（ログに平文は出さない）。確かめが終わったら smoke.js を元に戻す。
(async () => {
  for (let i = 0; i < 80; i++) {
    if (vm.runInContext('typeof MODEL!=="undefined"&&typeof STATS!=="undefined"&&STATS!==null', ctx)) break;
    await new Promise(r => setTimeout(r, 100));
  }
  const out = [];
  let err = 0;
  for (const d of dates) {
    const f = path.join(dataDir, d + '.json');
    if (!fs.existsSync(f)) continue;
    ctx.__races = readJSON(f).races || []; ctx.__d = d;
    // オッズを読まないまま一覧を開いた場合（殿の画面と同じ）→ 読み込み後の描き直しを待つ
    await vm.runInContext('(async()=>{dateSel=__d;races=__races;ODDS={date:null,races:{}};ANA_PICK={date:null};view="tobu";})()', ctx);
    CAP.length = 0;
    try { vm.runInContext('renderTobu("ana")', ctx); } catch (e) { err++; console.log('エラー', String(e && e.message || e).slice(0, 120)); }
    const first = CAP.slice();
    for (let i = 0; i < 50 && vm.runInContext('ODDS.date!==dateSel', ctx); i++) await new Promise(r => setTimeout(r, 100));
    await new Promise(r => setTimeout(r, 300));
    const html = CAP[CAP.length - 1] || '';
    const n1 = (first.join('').match(/ana-res2/g) || []).length;
    const cards = html.split('<button class="ana-card').slice(1);
    for (const c of cards) {
      const id = (c.match(/data-id="([^"]+)"/) || [])[1];
      const m = c.match(/<span class="ana-res2[^"]*">([^<]*)<\/span>/);
      const res = (c.match(/結果 ([0-9-]+) /) || [])[1] || null;
      out.push({ d, id, res, ana: m ? m[1] : null, firstRenderHasLine: n1 > 0, renders: CAP.length });
    }
    // 診断：カードの判定（renderTobu と同じ x.a）と、study と同じ判定（analyze(r)）の両方の理由
    ctx.__ids = JSON.stringify(cards.map(c => (c.match(/data-id="([^"]+)"/) || [])[1]));
    const diag = vm.runInContext(`(()=>{const ids=new Set(JSON.parse(__ids));const P=anaPickIds();const o=[];
      for(const r of races){const inCard=ids.has(r.id),inPick=P.has(r.id);if(!inCard&&!inPick)continue;
        const hasEx=!!(r.before&&r.before.complete);let a=null;try{a=analyze(r);}catch(e){}
        for(const k in AIANA_CACHE)delete AIANA_CACHE[k];let X=null;try{X=a?aiAnaForm(r,a):null;}catch(e){X={err:String(e)};}
        let tk=null;try{let a0=analyze({...r,before:null,odds:null});tk=tokuOK(r,a0);}catch(e){tk=String(e);}
        o.push({id:r.id,inCard,inPick,hasEx,toku:tk,X:X?{skip:X.skip||null,wait:!!X.wait,buy:!!X.buy,err:X.err||null}:null});}
      return JSON.stringify(o);})()`, ctx);
    out.push({ d, diag: JSON.parse(diag) });
    console.log(d, 'カード', cards.length, '描画', CAP.length, '回');
  }
  console.log('エラー', err);
  fs.writeFileSync(outFile, JSON.stringify(out));
  process.exit(0);
})();
