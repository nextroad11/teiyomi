// 展示が出そろったレースをアプリと同じ計算（docs/index.html の analyze）で見直し、
// 「1号艇が飛ぶ」確率が高ければ ntfy に通知する。
//
// 使い方: node scraper/alert.js <dataディレクトリ> <平文の学習結果ディレクトリ> [YYYYMMDD]
//   平文の学習結果ディレクトリには model.json / stats.json を置く（GitHub Actions で合言葉を使って復号したもの）
//   通知済みのレースは <data>/alerts/YYYYMMDD.json に残し、同じレースで二度送らない。
// 環境変数: NTFY_TOPIC（未設定なら通知せず、出すはずだった内容を表示するだけ）
//           NTFY_TOPIC_KIN（金城さん専用。特別戦アラートだけ送る）
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const BW_DAY_MAX = 12;         // B級ウォッチ「勝負候補」の通知は1日12件まで（多すぎると見なくなるため）
const TOBU_TH = 0.35;          // 1号艇が飛ぶ確率の基準（11/5〜11の982Rで、35%以上は実際に46%が飛んだ）
const APP_URL = 'https://nextroad11.github.io/teiyomi/';
const STOP_NIGE_ANA = true;   // 12/11 殿「穴レース・イン逃げレースの通知はいったん中止」。再開は殿の指示で false に

const [dataDir, plainDir, dateArg] = process.argv.slice(2);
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
  else if (['model.json', 'stats.json', 'report.json', 'ashi_conf.json'].includes(name)) file = path.join(plainDir, name);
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

async function notify(title, body, tags, env = 'NTFY_TOPIC') {
  const topic = (process.env[env] || '').trim();
  if (!topic) { console.log(`[通知なし・${env}未設定]`, title, '|', body); return env === 'NTFY_TOPIC'; }
  const r = await fetch(`https://ntfy.sh/${topic}`, {
    method: 'POST', body,
    headers: { Title: Buffer.from(title).toString('latin1') === title ? title : `=?UTF-8?B?${Buffer.from(title).toString('base64')}?=`, Priority: '4', Tags: tags, Click: APP_URL },
  });
  console.log('通知', r.status, title);
  return r.ok;
}

(async () => {
  // 起動処理（学習結果の読み込み）が終わるのを待つ
  for (let i = 0; i < 50; i++) {
    const ready = vm.runInContext('typeof MODEL!=="undefined"&&typeof STATS!=="undefined"&&STATS!==null&&ashiReady()', ctx);
    if (ready) break;
    await new Promise(r => setTimeout(r, 100));
  }
  if (!vm.runInContext('STATS!==null', ctx)) { console.log('学習結果が読めません'); process.exit(0); }
  if (!vm.runInContext('ashiReady()', ctx)) { console.log('足スコアの設定が読めません'); process.exit(1); }
  const dayFile = path.join(dataDir, today + '.json');
  if (!fs.existsSync(dayFile)) { console.log('今日のデータなし'); return; }
  const races = readJSON(dayFile).races || [];
  const alertDir = path.join(dataDir, 'alerts');
  fs.mkdirSync(alertDir, { recursive: true });
  const sentFile = path.join(alertDir, today + '.json');
  const sent = fs.existsSync(sentFile) ? readJSON(sentFile) : { tobu: [] };
  ctx.__races = races;
  let n = 0;
  // 12/2 殿：「1号艇が飛ぶ予測」の通知だけやめる（特別戦・ほかの通知はそのまま）。戻すときは true に
  const TOBU_ALERT = false;
  for (const r of races) {
    if (!TOBU_ALERT) break;
    if (sent.tobu.includes(r.id)) continue;
    const b = r.before;
    if (!b || !b.complete || !r.deadline) continue;
    const [h, m] = r.deadline.split(':').map(Number);
    if (!process.env.ALERT_TEST && (r.result || h * 60 + m < nowMin)) continue;   // 締切を過ぎたものは送らない（試験時は全部見る）
    ctx.__r = r;
    const res = vm.runInContext(`(()=>{const a=analyze(__r);if(!a)return null;let b0=null;try{b0=analyze({...__r,before:null});}catch(e){}
      const top=a.top[0];return {tobu:a.one.tobu,win:a.one.win,course:a.one.course,top:top.waku,topP:top.pWin,tobu0:b0?b0.one.tobu:null,
      honsen:a.honsen.map(c=>c.k).slice(0,4),ori:!!(__r.before&&__r.before.ori)};})()`, ctx);
    if (!res || res.tobu < TOBU_TH) continue;
    const pc = v => Math.round(v * 100) + '%';
    const title = `⚠️ 1号艇が飛ぶ予測 ${r.venue}${r.rno}R（締切${r.deadline}）`;
    const body = [
      `飛ぶ（4着以下）確率 ${pc(res.tobu)}${res.tobu0 != null ? `（展示前 ${pc(res.tobu0)}）` : ''}`,
      `1号艇の1着 ${pc(res.win)}${res.course !== 1 ? `・進入${res.course}コース` : ''}`,
      `本命 ${res.top}号艇（1着 ${pc(res.topP)}）`,
      `本線 ${res.honsen.join(' ')}`,
      res.ori ? '' : '※オリジナル展示はまだ（展示タイムまでで判定）',
    ].filter(Boolean).join('\n');
    if (await notify(title, body, 'warning,speedboat')) { sent.tobu.push(r.id); n++; }
  }
  fs.writeFileSync(sentFile, JSON.stringify(sent));
  console.log(`1号艇が飛ぶアラート ${n}件`);

  // ---- 特別戦アラート（11/26 殿）：特別戦ページに載るレース（前日のAIで選んだもの。12/16 殿の指示で「展示で浮上」はなし）で、
  //      展示とオリジナル展示が入って足スコアが確定したら通知する。オリ展が来ないまま締切5分前になったら、その時点で送る。
  try {
    sent.toku = sent.toku || [];
    vm.runInContext('races=__races', ctx);
    let k = 0;
    for (const r of races) {
      if (sent.toku.includes(r.id)) continue;
      const b = r.before;
      if (r.cancel || !b || !b.complete || !r.deadline) continue;   // 中止・順延のレースは送らない
      const [h, m] = r.deadline.split(':').map(Number);
      const left = h * 60 + m - nowMin;
      if (!process.env.ALERT_TEST && (r.result || left < 0)) continue;
      if (!b.ori && left > 5 && !process.env.ALERT_TEST) continue;          // 足スコアの確定（オリ展）を待つ
      ctx.__r = r;
      const x = vm.runInContext(`(()=>{let a0=null;try{a0=analyze({...__r,before:null,odds:null});}catch(e){}const a=analyze(__r);if(!a)return null;
        const pick=!!(a0&&tokuOK(__r,a0)),rise=false;if(!pick)return null; // 12/16 殿「特別戦(イン飛び)の展示後浮上はなしにしてほしい」
        const b1=(__r.boats||[]).find(q=>q.waku===1);if(!b1||!/^A/.test(b1.cls||''))return null; // 12/3 殿：通知は1号艇がA級のときだけ（殿・金城さんとも）
        const ink=a.ink?a.ink.km.slice(0,3).map(q=>q.waku+'号艇の'+q.km):[];
        const ashi=a.boats.filter(q=>q.ashi).sort((p,q)=>p.ashi.rank-q.ashi.rank).slice(0,3).map(q=>q.waku+'号艇'+(q.footGrade?'（足'+q.footGrade+'）':''));
        return {pick,rise,name:(__r.name||'').trim(),tobu0:a0?a0.one.tobu:null,tobu:a.one.tobu,man0:a0?a0.manP:null,man:a.manP,ink,ashi,lose:a.ink?a.ink.lose:null};})()`, ctx);
      if (!x) continue;
      const pc = v => v == null ? '-' : Math.round(v * 100) + '%';
      const title = `${x.rise ? '⬆ 展示で浮上・' : ''}特別戦 ${r.venue}${r.rno}R ${x.name}（締切${r.deadline}）`;
      const body = [
        `1号艇が飛ぶ ${pc(x.tobu0)} → ${pc(x.tobu)}（前日→展示後）`,
        `万舟期待 ${pc(x.man0)} → ${pc(x.man)}`,
        x.ink.length ? `インの負け方（上位）：${x.ink.join('・')}` : '',
        x.ashi.length ? `足スコア上位：${x.ashi.join('・')}` : '',
        b.ori ? '' : '※オリジナル展示はまだ（展示タイムまでで判定）',
      ].filter(Boolean).join('\n');
      if (await notify(title, body, 'trophy,speedboat')) { sent.toku.push(r.id); k++; }
      // 金城さん専用の通知先（NTFY_TOPIC_KIN）にも同じ内容を送る（11/27 殿）。未登録なら何もしない
      try { await notify(title, body, 'trophy,speedboat', 'NTFY_TOPIC_KIN'); } catch (e) {}
    }
    fs.writeFileSync(sentFile, JSON.stringify(sent));
    console.log(`特別戦アラート ${k}件`);
  } catch (e) { console.log('特別戦アラートでエラー（ほかの通知には影響なし）', String(e && e.message || e)); }

  // ---- 逃げレースの選定（12/9 殿）：展示とオッズが入った時点で逃げレースの選定基準を満たしたら通知する（殿あて・NTFY_TOPIC だけ）。
  //      オッズは動くので、賭けるかどうかの最終判断は見る人がする。1レース1回だけ送る。
  try {
    sent.nige = sent.nige || [];
    vm.runInContext('races=__races', ctx);
    ctx.__d = today;
    await vm.runInContext('(async()=>{dateSel=__d;ODDS={date:null,races:{}};await loadOdds(true);})()', ctx);
    let q = 0;
    // 12/11 殿「穴レース・イン逃げレースの通知はいったん中止」：送らない（上の races・オッズの準備は、後ろの予想の記録で使うので残す）
    for (const r of (STOP_NIGE_ANA ? [] : races)) {
      if (sent.nige.includes(r.id)) continue;
      if (r.cancel || !r.deadline || !(r.before && r.before.complete)) continue;
      const [h, m] = r.deadline.split(':').map(Number);
      if (!process.env.ALERT_TEST && (r.result || h * 60 + m < nowMin)) continue;
      ctx.__r = r;
      const x = vm.runInContext(`(()=>{const a=A(__r);if(!a||!a.combos)return null;const od=oddsOf(__r);const X=nigeSel(__r,a,od);if(!X.ok)return null;
        return {kind:X.kind,label:X.b.label,n:X.b.n,u:X.b.u,syn:X.syn,lose:X.lose,keys:X.b.keys,odds:X.b.keys.map(k=>od.o[k]),okind:od.kind,name:(__r.name||'').trim()};})()`, ctx);
      if (!x) continue;
      const title = `🚤 逃げレース ${r.venue}${r.rno}R（締切${r.deadline}）`;
      const body = [
        `${x.kind === 'tk' ? '特別戦' : '予選・一般戦'}・${x.name}`,
        `推奨 ${x.label}（${x.n}点・1点${x.u.toLocaleString()}円）`,
        `${x.n}点の合成 ${x.syn.toFixed(2)}倍・1号艇が負ける確率 ${Math.round(x.lose * 100)}%`,
        x.keys.map((k, i) => `${k} ${x.odds[i]}倍`).join(' / '),
        `オッズは${x.okind}。締切まで動くので、最後はアプリで確かめてください。`,
      ].join('\n');
      if (await notify(title, body, 'speedboat')) { sent.nige.push(r.id); q++; }
      // 12/10 殿：金城さんへの逃げレースの通知はなし（殿あてだけ）
    }
    fs.writeFileSync(sentFile, JSON.stringify(sent));
    console.log(`逃げレース通知 ${q}件`);
  } catch (e) { console.log('逃げレース通知でエラー（ほかの通知には影響なし）', String(e && e.message || e)); }

  // ---- 予想の記録（12/11 殿「間違った数字を出さない」）：画面に出す数字を、締切前の時点の値のまま記録する。
  //      AIは毎日学び直すので、あとから計算し直すと「答えを知っているAI」の数字になる。見張り（monitor.js）はこの記録で答え合わせをする。
  //      中身は予想そのものなので、合言葉で暗号化して置く（平文は残さない）。
  //      12/25〜：1レース1ファイル data/enc/predlog/YYYYMMDD/JJ-RR.json（zlib で縮めてから同じ PBKDF2＋AES-GCM）。
  //      前の記録と at 以外が同じなら書き直さない（1日ファイルを毎回まるごと暗号化し直して、data ブランチが1日約110MiB 増えていたため）。
  //      旧形式 data/enc/predlog/YYYYMMDD.json は読むだけ（monitor.js が両方を読む）。記録の項目・キーは前と同じ。
  try {
    if (process.env.APP_PASS) {
      const crypto = require('crypto'), zlib = require('zlib');
      const pw = Buffer.from(process.env.APP_PASS.trim().normalize('NFKC'), 'utf8');
      const key = crypto.pbkdf2Sync(pw, Buffer.from('teiyomi-v1'), 310000, 32, 'sha256');
      const dir = path.join(dataDir, 'enc', 'predlog', today); fs.mkdirSync(dir, { recursive: true });
      const fnOf = id => path.join(dir, id.slice(9) + '.json');             // 20261225-20-06 → 20-06.json
      const openBox = box => { const iv = Buffer.from(box.iv, 'base64'), ct = Buffer.from(box.ct, 'base64');
        const dc = crypto.createDecipheriv('aes-256-gcm', key, iv); dc.setAuthTag(ct.subarray(ct.length - 16));
        const raw = Buffer.concat([dc.update(ct.subarray(0, ct.length - 16)), dc.final()]); return JSON.parse((box.z ? zlib.inflateSync(raw) : raw).toString('utf8')); };
      const sameBody = (a, b) => { if (!a || !b) return false; const x = Object.assign({}, a), y = Object.assign({}, b); delete x.at; delete y.at; return JSON.stringify(x) === JSON.stringify(y); };
      let changed = 0, kept = 0;
      for (const r of races) {
        if (r.cancel || !r.deadline || !(r.before && r.before.complete)) continue;
        const [h, m] = r.deadline.split(':').map(Number);
        if (!process.env.PREDLOG_TEST && (r.result || h * 60 + m < nowMin)) continue;            // 締切を過ぎたら、最後に記録した値のまま
        ctx.__r = r;
        const x = vm.runInContext(`(()=>{const a=A(__r);if(!a||!a.cal)return null;const C=a.cal,R4=v=>v==null?null:Math.round(v*1e4)/1e4;
          const K=[];for(let x=1;x<=6;x++)for(let y=1;y<=6;y++)for(let z=1;z<=6;z++)if(x!==y&&y!==z&&x!==z)K.push(x+'-'+y+'-'+z);
          let sl=null,sc=null;try{const T=tenkaiOf(__r,a);sl=T.sl.map(x=>[x.waku,x.course,R4(x.pred),x.dent?1:0,x.lead>=0.03?1:0]);sc=T.sc.slice(0,3).map(x=>[x.waku,x.km,R4(x.p)]);}catch(e){}
          return {at:new Date().toISOString(),ver:typeof APP_VERSION!=='undefined'?APP_VERSION:null,pc:K.map(k=>R4(C.pc[k]||0)),w:['1','2','3','4','5','6'].map(k=>R4(C.w[k]||0)),p3:['1','2','3','4','5','6'].map(k=>R4(C.p3[k]||0)),
            in2:R4(C.one.in2),ink:a.ink?{lose:R4(a.ink.lose),km:a.ink.km.map(x=>[x.waku,x.km,R4(x.p)])}:null,sl,sc,course:a.boats.map(b=>[b.waku,b.course])};})()`, ctx);
        if (!x) continue;
        const fn = fnOf(r.id);
        let prev = null;
        if (fs.existsSync(fn)) { try { prev = openBox(readJSON(fn)); } catch (e) { prev = null; } }  // 開けなければ書き直す
        if (sameBody(prev, x)) { kept++; continue; }
        const iv = crypto.randomBytes(12), c = crypto.createCipheriv('aes-256-gcm', key, iv);
        const ct = Buffer.concat([c.update(zlib.deflateSync(Buffer.from(JSON.stringify(x), 'utf8'), { level: 9 })), c.final(), c.getAuthTag()]);
        fs.writeFileSync(fn, JSON.stringify({ v: 1, z: 1, iv: iv.toString('base64'), ct: ct.toString('base64') }));
        changed++;
      }
      const nDay = fs.readdirSync(dir).filter(f => /^\d{2}-\d{2}\.json$/.test(f)).length;
      console.log(`予想の記録 ${changed}件を更新・${kept}件は変わらず（今日 ${nDay}R）`);
    }
  } catch (e) { console.log('予想の記録でエラー（ほかの通知には影響なし）', String(e && e.message || e)); }

  // ---- 穴予想（AI）の買いレース（12/10 殿「穴レースで買いになった場合、通知を飛ばしてほしい」）：
  //      展示とオッズが入った時点で、アプリの穴予想（AI）が「買い」と判定したら通知する（殿あて NTFY_TOPIC と、12/10〜金城さんあて NTFY_TOPIC_KIN）。1レース1回だけ。
  try {
    sent.ana = sent.ana || [];
    let q = 0;
    for (const r of (STOP_NIGE_ANA ? [] : races)) { // 12/11 殿：いったん中止
      if (sent.ana.includes(r.id)) continue;
      if (r.cancel || !r.deadline || !(r.before && r.before.complete)) continue;
      const [h, m] = r.deadline.split(':').map(Number);
      if (!process.env.ALERT_TEST && (r.result || h * 60 + m < nowMin)) continue;
      ctx.__r = r;
      const x = vm.runInContext(`(()=>{if(!anaPickIds().has(__r.id))return null;const a=A(__r);if(!a||!a.combos)return null;const X=aiAnaForm(__r,a);if(!X||!X.f||!X.buy)return null;
        const b1=(__r.boats||[]).find(q=>q.waku===1)||{};
        return {cls:b1.cls||'?',label:X.f.label,keys:X.f.keys,st:X.S.st,tot:X.S.tot,odds:X.f.keys.map(k=>X.od.o[k]),okind:X.od.kind,name:(__r.name||'').trim()};})()`, ctx);
      if (!x) continue;
      const title = `🎯 穴予想の買い ${r.venue}${r.rno}R（締切${r.deadline}）`;
      const body = [
        `${x.name}・1号艇${x.cls}`,
        `${x.label}・6点・計${x.tot.toLocaleString()}円`,
        x.keys.map((k, i) => `${k} ${x.odds[i]}倍・${x.st[k]}円`).join(' / '),
        `オッズは${x.okind}。締切まで動くので、最後はアプリで確かめてください。`,
      ].join('\n');
      if (await notify(title, body, 'dart')) { sent.ana.push(r.id); q++; }
      // 12/10 殿「金城にも送って」：金城さん専用の通知先（NTFY_TOPIC_KIN）にも同じ内容を送る。未登録なら何もしない
      try { await notify(title, body, 'dart', 'NTFY_TOPIC_KIN'); } catch (e) {}
    }
    fs.writeFileSync(sentFile, JSON.stringify(sent));
    console.log(`穴予想の買い通知 ${q}件`);
  } catch (e) { console.log('穴予想の買い通知でエラー（ほかの通知には影響なし）', String(e && e.message || e)); }

  // ---- B級ウォッチ「勝負候補」：今節の足の評価S・Aの B級選手が出走し、展示後・公式オッズで
  //      その選手を1着か2着に置いた3連単に期待値の基準を満たす組があり、2着以内の確率が20%以上のとき
  try {
    const enc = path.join(dataDir, 'enc', 'bwatch', today + '.json');
    const plainBW = path.join(plainDir, 'bwatch.json');
    if (fs.existsSync(enc) && process.env.APP_PASS) {
      require('child_process').execFileSync('python', [path.join(__dirname, 'crypt.py'), 'decrypt', enc, plainBW], { stdio: 'ignore' });
    }
    if (!fs.existsSync(plainBW)) { console.log('B級ウォッチの評価なし'); return; }
    const BWD = readJSON(plainBW);
    if (BWD.date !== today) { console.log('B級ウォッチの評価が今日の分ではない'); return; }
    ctx.__bw = BWD;
    vm.runInContext('BW=__bw', ctx);
    sent.bw = sent.bw || [];
    let m = 0;
    for (const [js, v] of Object.entries(BWD.venues)) {
      const vmap = Object.fromEntries(v.players.map(p => [p.toban, p]));
      for (const p of v.players) {
        if (!['S', 'A'].includes(p.grade)) continue;
        for (const [rno, w] of p.today || []) {
          const r = races.find(x => x.jcd === +js && x.rno === rno);
          if (!r || !r.before || !r.before.complete || !r.deadline) continue;
          const key = `${r.id}#${p.toban}`;
          if (sent.bw.some(e => e.key === key)) continue;
          if (sent.bw.length >= BW_DAY_MAX) continue;            // 1日の通知は多くても BW_DAY_MAX 件まで
          const [h, mi] = r.deadline.split(':').map(Number);
          if (!process.env.ALERT_TEST && (r.result || h * 60 + mi < nowMin)) continue;
          ctx.__r = r; ctx.__vmap = vmap; ctx.__w = w;
          const x = vm.runInContext(`(()=>{const x=bwRace(__r,__vmap,__w);if(!x)return null;
            const mk=Object.fromEntries(x.a.combos.map(c=>[c.k,c.pMk]));
            return {p1:x.p1,p2:x.p2,real:x.real,rec:x.rec.map(c=>({k:c.k,odds:c.odds,ev:c.ev,p:c.p,mk:mk[c.k]||0}))};})()`, ctx);
          if (!x || !x.real || !x.rec.length || x.p2 < 0.2) continue;
          const pc = v2 => Math.round(v2 * 100) + '%';
          const first = x.rec.filter(c => +c.k.split('-')[0] === w).reduce((a, c) => a + c.ev, 0);
          const second = x.rec.filter(c => +c.k.split('-')[1] === w).reduce((a, c) => a + c.ev, 0);
          const aim = first >= second ? '1着' : '2着';
          const reasons = [];
          const z = p.z || [];
          if (z[2] != null && z[2] >= 1) reasons.push('伸び足優秀');
          if (z[1] != null && z[1] >= 1) reasons.push('回り足優秀');
          if (z[0] != null && z[0] >= 1) reasons.push('一周が速い');
          if (z[3] != null && z[3] >= 1) reasons.push('展示が良い');
          if (!reasons.length) reasons.push(`今節の足 ${p.N}人中${p.rank}位`);
          if (w <= 3) reasons.push('好枠');
          const best = x.rec[0];
          if (best.mk > 0 && best.p / best.mk >= 1.5) reasons.push('人気薄');
          const title = `B級穴選手・勝負候補 ${r.venue}${r.rno}R（締切${r.deadline}）`;
          const body = [
            '【B級穴選手・勝負候補】',
            `会場：${r.venue}`,
            `レース：${r.rno}R（締切${r.deadline}）`,
            `選手：${p.name}（${p.cls}・${w}号艇）`,
            `今節評価：${p.grade}（今節の足 ${p.N}人中${p.rank}位・計測${p.n}走）`,
            `狙い：${aim}（1着 ${pc(x.p1)}・2着以内 ${pc(x.p2)}）`,
            `理由：${reasons.join('・')}`,
            `推奨3連単：${x.rec.map(c => `${c.k}（${c.odds}倍）`).join(' ')}`,
            `期待値：${best.ev.toFixed(2)}（最大）`,
          ].join('\n');
          if (await notify(title, body, 'dart,speedboat')) {
            sent.bw.push({ key, toban: p.toban, grade: p.grade, waku: w, p1: x.p1, p2: x.p2, rec: x.rec.map(c => [c.k, c.odds, +c.ev.toFixed(3)]), at: new Date(Date.now() + 9 * 3600e3).toISOString().slice(11, 16) });
            m++;
          }
        }
      }
    }
    fs.writeFileSync(sentFile, JSON.stringify(sent));
    console.log(`B級ウォッチ 勝負候補の通知 ${m}件`);
  } catch (e) { console.log('B級ウォッチの通知でエラー（イン飛びアラートには影響なし）', String(e && e.message || e)); }

  // ---- v5 のシャドー記録（12/24 殿）：新モデルの締切前の予想を enc/predlog_v5 に別に残すだけ。通知・画面・既存の記録は変えない。
  //      別の処理（python）で動かし、失敗・時間切れ（170秒）でもここで止めて、ほかには影響させない。V5_SHADOW=0 で止められる。
  try {
    if (process.env.V5_SHADOW !== '0' && !dateArg) {
      const { spawnSync } = require('child_process');
      const run = exe => spawnSync(exe, [path.join(__dirname, 'shadow_v5.py'), '--data', dataDir], { timeout: 170000, encoding: 'utf8', env: process.env });
      let p = run('python');  // ワークフローの python（numpy・scipy を入れた方）。無ければ python3
      if (p.error && p.error.code === 'ENOENT') p = run('python3');
      const last = String(p.stdout || '').trim().split('\n').filter(Boolean).slice(-1)[0];
      console.log(last || (p.error ? 'v5 シャドー：起動できず（ほかには影響なし）' : 'v5 シャドー：出力なし'));
    }
  } catch (e) { console.log('v5 シャドーでエラー（ほかには影響なし）'); }
})();
