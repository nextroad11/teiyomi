'use strict';
// NEXUS 用：艇読みAI（docs/index.html の analyze など）を Node の中で動かす。読み取り専用。
// 学習結果（enc/model.json・enc/stats.json）は環境変数 APP_PASS で開けてメモリにだけ置く（ファイルやログに出さない）。
const vm = require('vm');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const SALT = 'teiyomi-v1', ITER = 310000;
function decryptBox(pass, box) {
  const key = crypto.pbkdf2Sync(Buffer.from(pass.normalize('NFKC').trim(), 'utf8'), SALT, ITER, 32, 'sha256');
  const iv = Buffer.from(box.iv, 'base64'), all = Buffer.from(box.ct, 'base64');
  const d = crypto.createDecipheriv('aes-256-gcm', key, iv);
  d.setAuthTag(all.subarray(all.length - 16));
  return Buffer.concat([d.update(all.subarray(0, all.length - 16)), d.final()]).toString('utf8');
}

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
      if (k === 'classList') return { add() {}, remove() {}, toggle() {}, contains() { return false; } };
      return P;
    },
    apply() { return P; }, set() { return true; },
  });
  return P;
}

// source.get(name) → JSON または null（data ブランチのファイル名。例 '20261205.json'・'odds/20261205.json'）
async function createEngine({ source, appPass, htmlPath }) {
  const html = fs.readFileSync(htmlPath || path.join(__dirname, '..', 'docs', 'index.html'), 'utf8');
  const appVersion = (html.match(/const APP_VERSION='(\d+)'/) || [])[1] || '0';
  let plain = {}, modelHash = 'none';
  if (appPass) {
    for (const n of ['model.json', 'stats.json']) {
      const box = await source.get('enc/' + n);
      if (box) plain[n] = decryptBox(appPass, box);
    }
    if (plain['model.json']) modelHash = crypto.createHash('sha256').update(plain['model.json']).digest('hex').slice(0, 8);
  }
  const fetchFn = async url => {
    const u = String(url).split('?')[0];
    const name = u.includes('/data/') ? u.split('/data/')[1] : u.split('/').pop();
    let body = null;
    if (plain[name]) body = plain[name];
    else if (!name.startsWith('enc/')) { const j = await source.get(name); if (j) body = JSON.stringify(j); }
    if (body == null) return { ok: false, status: 404, json: async () => ({}), text: async () => '' };
    return { ok: true, status: 200, json: async () => JSON.parse(body), text: async () => body };
  };
  const store = new Map();
  const document = { querySelector: () => stub(), querySelectorAll: () => [], getElementById: () => stub(), addEventListener() {}, createElement: () => stub(), body: stub(), documentElement: stub() };
  const ctx = {
    document, window: null, navigator: { clipboard: { writeText: async () => {} } },
    localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k) },
    fetch: fetchFn, setInterval: () => 0, clearInterval() {}, setTimeout, clearTimeout, console: { log() {}, warn() {}, error() {} },
    crypto: crypto.webcrypto, TextEncoder, TextDecoder,
    atob: s => Buffer.from(s, 'base64').toString('binary'), btoa: s => Buffer.from(s, 'binary').toString('base64'),
    matchMedia: () => ({ matches: false, addEventListener() {} }), location: { search: '', hash: '' }, history: { replaceState() {} },
    alert() {}, Intl, Date, Math, JSON,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
  vm.runInContext(scripts[scripts.length - 1], ctx, { filename: 'index.html' });
  for (let i = 0; i < 100; i++) { if (vm.runInContext('typeof STATS!=="undefined"&&STATS!==null', ctx)) break; await new Promise(r => setTimeout(r, 100)); }
  const ready = !!plain['model.json'] && vm.runInContext('typeof STATS!=="undefined"&&STATS!==null', ctx);

  let lock = Promise.resolve();
  // その日のレースを読み込み、締切が近いレースの予想を作る（呼び出しは1本ずつ）
  function predictDay(day, races, filter) {
    const run = async () => {
      ctx.__races = races; ctx.__d = day; ctx.__ids = races.filter(filter).map(r => r.id);
      await vm.runInContext('(async()=>{dateSel=__d;races=__races;ODDS={date:null,races:{}};await loadOdds(true);})()', ctx);
      return vm.runInContext(`(()=>{const out=[];
        for(const id of __ids){const r=races.find(x=>x.id===id);if(!r)continue;let a=null;try{a=analyze(r);}catch(e){}if(!a||!a.combos)continue;
          const x={id:r.id,exhib:!!(r.before&&r.before.complete),odds:null,kinds:[]};
          try{const F=formsOf(a);if(F&&F.h)x.kinds.push({kind:'ai',keys:F.h.keys,p:F.h.p});}catch(e){}
          try{const X=aiAnaForm(r,a);if(X&&X.f&&X.od){const ks=X.f.keys;x.kinds.push({kind:'ana',keys:ks,p:ks.reduce((t,k)=>t+((a.combos.find(c=>c.k===k)||{}).pAi||0),0),mult:1/ks.reduce((t,k)=>t+1/X.od.o[k],0),od:X.od.kind});}}catch(e){}
          try{const K=personForms('kin',a,r);if(K&&K.a&&K.a.kin2)x.kinds.push({kind:'toku',keys:K.a.keys,p:K.a.p,mult:K.a.mult,od:K.od&&K.od.kind});}catch(e){}
          out.push(x);}
        return out;})()`, ctx);
    };
    const p = lock.then(run, run); lock = p.catch(() => {}); return p;
  }
  return { ready, appVersion, modelVersion: `teiyomi-app${appVersion}-model${modelHash}`, predictDay };
}
module.exports = { createEngine, decryptBox };
