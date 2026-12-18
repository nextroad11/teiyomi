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


// 12/5 殿「穴レースと特別戦で合成オッズの条件を満たしたレースで、上位12点の発生確率を足した値に入る目安はあるか」の集計。
// 本番には使わない。結果はレースごとの数字だけを出す（ワークフローで公開鍵の封をしてから取り出す）。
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
    ctx.__races = readJSON(f).races || []; ctx.__d = d; ctx.__nores = fs.existsSync('study/nores.txt');
    await vm.runInContext('(async()=>{dateSel=__d;races=__races;ODDS={date:null,races:{}};await loadOdds(true);})()', ctx);
    const rows = vm.runInContext(`(()=>{const ana=anaPickIds();const out=[];
      for(const r of races){if(r.cancel||r.lateCard)continue;const res=r.result;if(!res||(!__nores&&(!res.order||!res.payout)))continue;
        let a0=null,a=null;try{a0=analyze({...r,before:null,odds:null});}catch(e){}try{a=analyze(r);}catch(e){}
        if(!a||!a.combos)continue;const isAna=ana.has(r.id);let isToku=false;try{isToku=!!a0&&tokuOK(r,a0);}catch(e){}
        let tb=false;try{tb=r.jcd!==3&&['ippan','G3','G3b'].includes(r.grade)&&!bigGradeDay(r)&&tokuLineup(r);}catch(e){}const lose0=a0&&a0.ink?a0.ink.lose:null;const isTB=tb;
        const e=ODDS.races[r.id]||{};const ok=(e.pre&&e.pre.o)?'pre':(e.final&&e.final.o)?'final':null;const pre=ok?e[ok].o:null;
        const cs=a.combos.filter(c=>c.k[0]!=='1').sort((x,y)=>y.pAi-x.pAi);const t12=cs.slice(0,12),t18=cs.slice(0,18);
        const hasO=!!pre&&t18.every(c=>pre[c.k]);
        const M=X=>hasO?1/X.reduce((t,c)=>t+1/pre[c.k],0):null,S=X=>X.reduce((t,c)=>t+c.pAi,0);
        const hp={};for(const c of a.combos){if(c.k[0]!=='1')hp[c.k[0]]=(hp[c.k[0]]||0)+c.pAi;}const hs=Object.values(hp).sort((x,y)=>y-x);
        const inv=pre?Object.values(pre).reduce((t,v)=>t+1/v,0):0,m1=pre?Object.entries(pre).filter(([k])=>k[0]==='1').reduce((t,[,v])=>t+1/v,0)/inv:null;
        const b1=(r.boats||[]).find(b=>b.waku===1)||{};
        out.push({id:r.id,ana:isAna,toku:isToku,cls1:b1.cls||'',p12:S(t12),m12:M(t12),p18:S(t18),m18:M(t18),
          hit12:t12.some(c=>c.k===res.order),hit18:t18.some(c=>c.k===res.order),res:res.order,pay:res.payout,
          share:hs[0]/hs.reduce((t,v)=>t+v,0),gap:hs[0]-hs[1],lose:1-a.combos.filter(c=>c.k[0]==='1').reduce((t,c)=>t+c.pAi,0),m1,
          preAt:ok==='pre'?e.pre.at:null,mins:ok==='pre'?e.pre.mins:null,oddsKind:hasO?ok:null,tb:isTB,lose0,venue:r.venue,rno:r.rno,deadline:r.deadline,grade:r.grade,name:r.name||'',pk12:t12.map(c=>Math.round(c.pAi*1e5)/1e5),keys12:t12.map(c=>c.k),k18:t18.map(c=>[c.k,Math.round(c.pAi*1e5)/1e5,pre&&pre[c.k]?pre[c.k]:null]),venueJ:r.jcd,odds12:hasO?t12.map(c=>pre[c.k]):null,
          mk:(()=>{try{return makuriHits(r,a).map(h=>({w:h.b.waku,c:h.c,s:!!h.both}));}catch(e){return null;}})(),exDone:!!(r.before&&r.before.complete),
          nsel:(()=>{try{const X=nigeSel(r,a,ok?{o:pre}:null);return {ok:X.ok,kind:X.kind||null,why:X.why||null,keys:X.b?X.b.keys:null,u:X.b?X.b.u:null,syn:X.syn||null};}catch(e){return String(e);}})(),aif:(()=>{try{const X=aiAnaForm(r,a);if(!X)return null;return X.f?{buy:true,label:X.f.label,keys:X.f.keys,st:X.S.st,tot:X.S.tot}:{buy:false,why:X.skip||(X.wait?'wait':null)};}catch(e){return String(e);}})(),inkLose:a.ink?a.ink.lose:null,c1:a.combos.filter(c=>c.k[0]==='1').map(c=>[c.k,Math.round(c.pAi*1e5)/1e5,pre&&pre[c.k]?pre[c.k]:null]),tobu:a.one?a.one.tobu:null,
          n9:(()=>{try{const b=nigeBet6(a);if(!b)return null;return {keys:b.keys,p:b.p,label:b.label,odds:pre&&b.keys.every(k=>pre[k])?b.keys.map(k=>pre[k]):null};}catch(e){return null;}})()});}
      return out;})()`, ctx);
    console.log(d, rows.length + 'R');
    out.push(...rows);
  }
  fs.writeFileSync(outFile, JSON.stringify(out));
  console.log('合計', out.length + 'R');
})();
