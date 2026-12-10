'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const BW_DAY_MAX = 12;         // B級ウォッチ「勝負候補」の通知は1日12件まで（多すぎると見なくなるため）
const TOBU_TH = 0.35;          // 1号艇が飛ぶ確率の基準（11/5〜11の982Rで、35%以上は実際に46%が飛んだ）
const APP_URL = 'https://nextroad11.github.io/teiyomi/';

const [dataDir, plainDir, outFile, ...dates] = process.argv.slice(2);
const dateArg = null;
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




// ---- 見張り（12/11 殿「間違った数字を出さない。できないなら自分で自分を監視するシステムを作って」）
// 毎日、直近14日の結果で、画面に出るAIの数字（補正後）が実際とずれていないかを確かめる。全画面の描画も一度通してエラーを数える。
// ずれ（またはエラー）があれば殿（NTFY_TOPIC）に通知する。予想の中身・学習結果はログにも通知にも出さない（帯ごとの「AI→実際」の割合だけ）。
const TOL = 0.06;   // 帯の平均で6ポイント以上ずれ、しかも偶然では説明できない（95%の幅の外）ときだけ「ずれ」とする
const MINN = 80;    // 帯のレース（艇）数がこれ未満なら判定しない
async function notify(title, body) {
  const topic = (process.env.NTFY_TOPIC || '').trim();
  if (!topic || topic === 'none') { console.log('[通知なし]', title, '|', body); return; }
  const r = await fetch(`https://ntfy.sh/${topic}`, { method: 'POST', body, headers: { Title: `=?UTF-8?B?${Buffer.from(title).toString('base64')}?=`, Priority: '4', Tags: 'warning' } });
  console.log('通知', r.status);
}
(async () => {
  for (let i = 0; i < 80; i++) {
    if (vm.runInContext('typeof MODEL!=="undefined"&&typeof STATS!=="undefined"&&STATS!==null', ctx)) break;
    await new Promise(r => setTimeout(r, 100));
  }
  const jstNow = new Date(Date.now() + 9 * 3600e3);
  const days = [];
  for (let i = 0; i < 14; i++) { const t = new Date(jstNow.getTime() - i * 864e5); days.push(t.toISOString().slice(0, 10).replace(/-/g, '')); }
  const M = {}; // name -> [{p, y}]
  const add = (k, p, y) => { if (p == null || !isFinite(p)) return; (M[k] = M[k] || []).push([p, y ? 1 : 0]); };
  let races = 0, renderRun = 0, renderErr = 0; const RE = {};
  const slit = { rho: [], dent: [0, 0], lead: [0, 0] };
  for (const d of days.slice().reverse()) {
    const f = path.join(dataDir, d + '.json');
    if (!fs.existsSync(f)) continue;
    ctx.__races = readJSON(f).races || []; ctx.__d = d;
    await vm.runInContext('(async()=>{dateSel=__d;races=__races;ODDS={date:null,races:{}};await loadOdds(true);ANA_PICK={date:null};})()', ctx);
    const rows = vm.runInContext(`(()=>{const out=[];
      for(const r of races){const res=r.result||{};if(r.cancel||!res.order||!(r.before&&r.before.complete))continue;let a=null;try{a=A(r);}catch(e){}if(!a||!a.cal)continue;
        const o=res.order.split('-'),C=a.cal,P=k=>C.pc[k]||0;
        const head=o[0],pH=C.w[head]||0,cond=[];
        if(pH>0)for(const w of ['1','2','3','4','5','6']){if(w===head)continue;let p2=0,p3=0;for(const k in C.pc){if(k[0]!==head)continue;if(k[2]===w)p2+=C.pc[k];if(k[4]===w)p3+=C.pc[k];}cond.push([p2/pH,o[1]===w,p3/pH,o[2]===w]);}
        let ck=null;try{ck=tenkaiCheck(r,a);}catch(e){}
        let sc=null;try{sc=tenkaiOf(r,a).sc[0];}catch(e){}
        const ord=a.boats.slice().sort((x,y)=>(C.w[String(y.waku)]||0)-(C.w[String(x.waku)]||0));
        out.push({o,km:res.km||null,w:C.w,p3:C.p3,p2:C.p2,one:C.one,ink:a.ink?{lose:a.ink.lose,km:a.ink.km.map(x=>[x.waku,x.km,x.p])}:null,
          pk:P(res.order),pall:Object.entries(C.pc).map(([k,v])=>[v,k===res.order]),cond,
          ck:ck?{same:ck.same,rho:ck.rho,rows:ck.rows.map(x=>[!!x.dent,!!x.actDent,x.course>1&&x.lead>=0.03,!!x.actLead,x.course])}:null,
          sc:sc?[sc.waku,sc.km,sc.p]:null,mark:ord[0].waku});}
      return out;})()`, ctx);
    for (const x of rows) {
      races++;
      for (const w of ['1', '2', '3', '4', '5', '6']) {
        const g = w === '1' ? '1号艇' : '2〜6号艇';
        add(`1着率（${g}）`, x.w[w] || 0, x.o[0] === w);
        add(`3連対（${g}）`, x.p3[w] || 0, x.o.includes(w));
      }
      add('1号艇の2連対', x.one.in2, x.o.slice(0, 2).includes('1'));
      add('1号艇が飛ぶ', x.one.tobu, !x.o.includes('1'));
      if (x.ink) { add('負け方の予想（1号艇が負ける）', x.ink.lose, x.o[0] !== '1'); if (x.km) for (const [w, km, p] of x.ink.km) add('負け方の予想（艇×決まり手）', p, x.o[0] === String(w) && x.km === km); }
      for (const [p2, y2, p3, y3] of x.cond) { add('先頭艇別2着率', p2, y2); add('先頭艇別3着率', p3, y3); }
      for (const [p, y] of x.pall) add('各出目の発生確率', p, y);
      if (x.sc && x.km) add('1マークの形（一番ありそうな形）', x.sc[2], x.o[0] === String(x.sc[0]) && x.km === x.sc[1]);
      if (x.ck && x.ck.same) { if (x.ck.rho != null) slit.rho.push(x.ck.rho); for (const [dp, da, lp, la] of x.ck.rows) { if (dp) { slit.dent[0]++; slit.dent[1] += da; } if (lp) { slit.lead[0]++; slit.lead[1] += la; } } }
    }
    // 描画のエラー（今日と昨日だけ）
    if (d >= days[1]) {
      const views = ['renderTobu("ana")', 'renderTobu("toku")', 'renderNigeList()', 'renderYoso()', 'renderPerson("ike")', 'renderPerson("kin")', 'renderMan()', 'renderRec()', 'renderTk()'];
      for (const v of views) { renderRun++; try { vm.runInContext(v, ctx); } catch (e) { renderErr++; RE[v + ': ' + String(e && e.message || e).slice(0, 80)] = 1; } }
      const ids = vm.runInContext('races.filter(r=>!r.cancel).map(r=>r.id)', ctx);
      for (const id of ids.filter((_, i) => i % 5 === 0)) { ctx.__id = id;
        for (const v of ['renderSelf(false)', 'renderSelf(true)', 'summaryHtml(R,A(R),resultOf(R))', 'headHtml(R,A(R))', 'tobiTopHtml(R,A(R),false)', 'tobiTopHtml(R,A(R),true)', 'nigeRecHtml(R,A(R))']) {
          renderRun++; try { vm.runInContext(`(()=>{const R=races.find(x=>x.id===__id);raceId=R.id;jcdSel=R.jcd;return ${v};})()`, ctx); } catch (e) { renderErr++; RE[v + ': ' + String(e && e.message || e).slice(0, 80)] = 1; } } }
    }
  }
  // 判定
  const BINS = { '各出目の発生確率': [0, .01, .03, .05, .08, .12, .2, 1.01], '負け方の予想（艇×決まり手）': [0, .02, .05, .1, .15, .2, .3, 1.01] };
  const lines = [], bad = [];
  for (const [k, arr] of Object.entries(M)) {
    const B = BINS[k] || [0, .1, .2, .3, .4, .5, .6, .7, .8, .9, 1.01];
    const parts = [];
    for (let i = 0; i < B.length - 1; i++) {
      const s = arr.filter(([p]) => p >= B[i] && p < B[i + 1]); if (s.length < MINN) continue;
      const pm = s.reduce((t, [p]) => t + p, 0) / s.length, ym = s.reduce((t, [, y]) => t + y, 0) / s.length;
      const se = Math.sqrt(Math.max(pm * (1 - pm), 1e-4) / s.length);
      const off = Math.abs(pm - ym) >= TOL && Math.abs(pm - ym) > 1.96 * se;
      parts.push(`${Math.round(pm * 100)}→${Math.round(ym * 100)}%(${s.length})${off ? '★' : ''}`);
      if (off) bad.push(`${k}：AI ${Math.round(pm * 100)}% → 実際 ${Math.round(ym * 100)}%（${s.length}）`);
    }
    lines.push(`${k}：${parts.join(' ')}`);
  }
  const rho = slit.rho.length ? slit.rho.reduce((t, v) => t + v, 0) / slit.rho.length : null;
  lines.push(`スリット：並びの一致 ${rho == null ? '-' : rho.toFixed(2)}（基準0.33）・凹み ${slit.dent[0] ? Math.round(slit.dent[1] / slit.dent[0] * 100) : '-'}%（基準41%）・のぞき ${slit.lead[0] ? Math.round(slit.lead[1] / slit.lead[0] * 100) : '-'}%（基準43%）`);
  if (rho != null && slit.rho.length >= 300 && rho < 0.25) bad.push(`スリットの並びの一致が ${rho.toFixed(2)}（基準0.33）`);
  if (slit.dent[0] >= 300 && slit.dent[1] / slit.dent[0] < 0.33) bad.push(`スリットの凹みの当たりが ${Math.round(slit.dent[1] / slit.dent[0] * 100)}%（基準41%）`);
  if (slit.lead[0] >= 300 && slit.lead[1] / slit.lead[0] < 0.35) bad.push(`スリットののぞきの当たりが ${Math.round(slit.lead[1] / slit.lead[0] * 100)}%（基準43%）`);
  lines.push(`画面の描画：${renderRun}回・エラー${renderErr}`);
  if (renderErr) bad.push(`画面の描画でエラー ${renderErr}回（${Object.keys(RE).slice(0, 3).join(' / ')}）`);
  if (races < 300) bad.push(`見張りに使えたレースが${races}Rしかない（データの取り込みを確認）`);
  console.log(`見張り 直近14日 ${races}R`); lines.forEach(l => console.log(l));
  fs.writeFileSync(outFile, JSON.stringify({ at: new Date().toISOString(), races, bad, lines }));
  if (bad.length) await notify('⚠ 艇読みAI 見張り：数字のずれ・エラー', `直近14日の${races}Rで確かめた結果\n` + bad.slice(0, 8).join('\n') + '\n（★の帯は、AIの値と実際が6ポイント以上ずれ、偶然では説明できない）');
  else console.log('ずれ・エラーなし（通知しない）');
  process.exit(0);
})();
