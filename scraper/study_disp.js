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



// 12/11 殿「根本から全部作り直し」：全レースの前日・展示後のAIの全120通りの確率、締切前オッズ、結果を出す（集計用・本番には使わない）
(async () => {
  for (let i = 0; i < 80; i++) {
    if (vm.runInContext('typeof MODEL!=="undefined"&&typeof STATS!=="undefined"&&STATS!==null', ctx)) break;
    await new Promise(r => setTimeout(r, 100));
  }
  if (!vm.runInContext('STATS!==null', ctx)) { console.log('学習結果が読めません'); process.exit(1); }
  const out = [];
  for (const d of dates) {
    const f = path.join(dataDir, d + '.json');
    if (!fs.existsSync(f)) { console.log(d, 'データなし'); continue; }
    ctx.__races = readJSON(f).races || []; ctx.__d = d;
    await vm.runInContext('(async()=>{dateSel=__d;races=__races;ODDS={date:null,races:{}};await loadOdds(true);})()', ctx);
    const rows = vm.runInContext(`(()=>{const R4=v=>v==null?null:Math.round(v*1e4)/1e4,out=[];
      for(const r of races){const res=r.result||{};if(r.cancel||!res.order)continue;let a=null;try{a=A(r);}catch(e){}if(!a||!a.combos)continue;
        let sl=null,sc=null;try{const T=tenkaiOf(r,a);sl=T.sl.map(x=>[x.waku,x.course,R4(x.pred),x.dent?1:0,x.lead>=0.03?1:0]);sc=T.sc.slice(0,8).map(x=>[x.waku,x.km,R4(x.p)]);}catch(e){}
        let ck=null;try{const C=tenkaiCheck(r,a);if(C)ck={same:C.same,rho:C.rho==null?null:R4(C.rho)};}catch(e){}
        const p3=b=>b.course===1&&a.one&&a.one.in3!=null?a.one.in3:a.combos.reduce((t,c)=>t+(c.k.split('-').includes(String(b.waku))?c.pAi:0),0);
        out.push({id:r.id,kd:raceKind(r),gr:r.grade,ex:!!(r.before&&r.before.complete),res:res.order,pay:res.payout,km:res.km||null,st:res.st||null,
          b:a.boats.map(b=>[b.waku,b.course,R4(b.pWin),R4(p3(b)),b.footGrade||null,b.foot!=null?R4(b.foot):null]),
          one:a.one?[R4(a.one.win),R4(a.one.in2),R4(a.one.in3),R4(a.one.tobu)]:null,man:R4(a.manP),lv:a.level,
          ink:a.ink?{lose:R4(a.ink.lose),raw:R4(a.ink.loseRaw),ai:R4(a.ink.loseAI),km:(a.ink.km||[]).map(x=>[x.waku??null,x.km??x.k??null,R4(x.p??x.pr??null)])}:null,
          sl,sc,ck});}
      return out;})()`, ctx);
    console.log(d, rows.length + 'R');
    out.push(...rows);
  }
  fs.writeFileSync(outFile, JSON.stringify(out));
  console.log('合計', out.length + 'R');
  process.exit(0);
})();
