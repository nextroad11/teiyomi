// 穴（検証中）のバックテスト —— GitHub Actions で動かす（.github/workflows/ana2.yml）
//
// 未来の情報を使わないために
//  - AIの重み（model.json）と選手の成績（stats.json）は、その日の0時（日本時間）より前に保存された版を、data ブランチの履歴から取り出して使う
//  - 校正の重み a・b と買い方の基準は「学習期間」だけで決め、「検証期間」の成績はそのあと1回だけ数える
//  - オッズは締切前のもの（締切の約1分前に取ったもの）。確定オッズは使わない
// 書き出すのは合計の数字と、検証期間に買ったレースの一覧だけ（AIの確率そのものは書き出さない。リポジトリは公開のため）
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import { execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const ANA2 = require('../docs/ana2.js');

const arg = (k, d) => { const i = process.argv.indexOf('--' + k); return i > 0 ? process.argv[i + 1] : d; };
const DATA = arg('data', 'data'), DOCS = arg('docs', 'docs'), SPLIT = arg('split', '20261127');
// 12/6 先の期間（前向きの検証）：12/6〜は、12/6 0:30 に決めて固定した買い方だけで成績を取る（基準の選び直しはしない）
const FWD = arg('fwd', '20261206');
const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..');
const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);

// ---------------------------------------------------------------- 日付とファイル
const dates = fs.readdirSync(path.join(DATA, 'odds')).map(f => f.slice(0, 8)).filter(d => /^\d{8}$/.test(d) && fs.existsSync(path.join(DATA, d + '.json'))).sort();
log('日付', dates.length, dates[0], '〜', dates[dates.length - 1]);

// その日の0時（日本時間）より前に保存された版
const verCache = {};
const NODECRYPT = process.argv.includes('--nodecrypt');   // 手元での動作確認用（鍵なし：AIは初期の重み・選手の成績なし）
function versionOf(file, date) {
  if (NODECRYPT) return { hash: 'none', data: file.includes('model') ? {} : null };
  const before = `${date.slice(0, 4)}-${date.slice(4, 6)}-${date.slice(6, 8)} 00:00:00 +0900`;
  const h = execFileSync('git', ['-C', DATA, 'log', '-1', '--format=%H', `--before=${before}`, 'HEAD', '--', file], { encoding: 'utf8' }).trim();
  if (!h) throw new Error(`${file} の ${date} より前の版がない`);
  const key = file + '@' + h;
  if (!verCache[key]) {
    const box = path.join('/tmp', key.replace(/[^\w.@-]/g, '_') + '.box'), out = box + '.json';
    fs.writeFileSync(box, execFileSync('git', ['-C', DATA, 'show', `${h}:${file}`], { maxBuffer: 1 << 28 }));
    execFileSync('python', [path.join(ROOT, 'scraper/crypt.py'), 'decrypt', box, out], { stdio: 'inherit' });
    verCache[key] = { hash: h.slice(0, 8), data: JSON.parse(fs.readFileSync(out, 'utf8')) };
    fs.unlinkSync(box); fs.unlinkSync(out);
  }
  return verCache[key];
}

// ---------------------------------------------------------------- 画面（index.html）のAIで各レースを計算
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.json': 'application/json', '.png': 'image/png' };
const server = http.createServer((q, r) => { const f = path.join(DOCS, decodeURIComponent(q.url.split('?')[0]).replace(/^\/+/, '') || 'index.html'); fs.readFile(f, (e, b) => { if (e) { r.writeHead(404); r.end(); return; } r.writeHead(200, { 'content-type': mime[path.extname(f)] || 'application/octet-stream' }); r.end(b); }); }).listen(8123);
let chromium;
try { ({ chromium } = await import('playwright')); } catch (_) { ({ chromium } = createRequire('/opt/npm-tools/node_modules/')('playwright')); }
const browser = await chromium.launch();
const page = await browser.newPage();
page.on('pageerror', e => log('pageerror', e.message));
await page.goto('http://localhost:8123/index.html');
await page.waitForFunction(() => typeof analyze === 'function' && typeof ana2Input === 'function' && typeof ikeAnaBet === 'function');
await page.evaluate(() => { window.__M0 = JSON.parse(JSON.stringify(MODEL)); });

const rows = [], versions = {};
for (const d of dates) {
  const m = versionOf('enc/model.json', d), s = versionOf('enc/stats.json', d);
  versions[d] = { model: m.hash, stats: s.hash, trainedAt: m.data.trainedAt || null };
  const day = JSON.parse(fs.readFileSync(path.join(DATA, d + '.json'), 'utf8'));
  const odds = JSON.parse(fs.readFileSync(path.join(DATA, 'odds', d + '.json'), 'utf8'));
  const got = await page.evaluate(([m, stats, day, odds]) => {
    const M0 = window.__M0;
    MODEL = { ...M0, ...m, weights: { ...M0.weights, ...(m.weights || {}) }, market: { ...M0.market, ...(m.market || {}), cls: { ...M0.market.cls, ...((m.market || {}).cls || {}) } }, ana: { ...M0.ana, ...(m.ana || {}) } };
    STATS = stats; ODDS = { date: day.date, races: odds.races || {} }; cache.clear();
    const out = [];
    for (const r of day.races || []) {
      const res = r.result; if (!res || !res.order || !res.payout) continue;
      const e = ODDS.races[r.id]; if (!e || !e.pre || !e.pre.o) continue;
      let a; try { a = analyze(r); } catch (_) { continue; } if (!a || !a.combos) continue;
      const inp = ana2Input(r, a, e.pre.o, e.pre.at);
      let o1 = null, o2 = null, o3 = null;
      try { const X = ikeAnaBet(r, a); if (X && X.f) o1 = { keys: X.f.keys, st: X.f.S.st, tot: X.f.S.tot }; } catch (_) { }
      try { const f = aiAnaBest(a, e.pre.o); if (f) o2 = { keys: f.keys }; } catch (_) { }
      try { if (a.form && a.form.a) o3 = { keys: a.form.a.keys }; } catch (_) { }
      out.push({ id: r.id, jcd: r.jcd, date: r.date, inp, res: { order: res.order, payout: res.payout, pop: res.pop ?? null }, mins: e.pre.mins ?? null, o1, o2, o3 });
    }
    return out;
  }, [m.data, s.data, day, odds]);
  rows.push(...got);
  log(d, 'レース', got.length, 'model', m.hash, 'stats', s.hash);
}
await browser.close(); server.close();

// ---------------------------------------------------------------- 集計
const train = rows.filter(x => x.date < SPLIT), test = rows.filter(x => x.date >= SPLIT && x.date < FWD), fwd = rows.filter(x => x.date >= FWD);
log('学習', train.length, '検証', test.length);
const prep = x => { if (!x.__ai) { x.__ai = ANA2.aiArray(x.inp.ai); x.__mk = ANA2.marketProbs(x.inp.odds); x.__win = ANA2.IDX[x.res.order]; } return x; };
const samples = list => list.map(prep).filter(x => x.__mk && x.__win != null).map(x => ({ ai: x.__ai, mk: x.__mk, win: x.__win }));

const FIT = ANA2.fit(samples(train));
log('校正（学習期間）', FIT);

function evenSplit(keys, odds, budget = 10000, unit = 100) { // どの目が当たっても同じくらい戻る配分
  const inv = keys.reduce((s, k) => s + 1 / odds[k], 0), st = {}; let tot = 0;
  for (const k of keys) { st[k] = Math.max(unit, Math.floor(budget / odds[k] / inv / unit) * unit); tot += st[k]; }
  return { st, tot };
}
const band = o => o < 50 ? '50倍未満' : o < 100 ? '50〜100倍' : o < 200 ? '100〜200倍' : o < 500 ? '200〜500倍' : '500倍以上';
const ptsBand = n => n <= 2 ? '1〜2点' : n <= 5 ? '3〜5点' : n <= 9 ? '6〜9点' : n <= 15 ? '10〜15点' : '16点以上';

// bets: [{date,id,jcd,st,tot,n,odds,res}] を時刻順に
function metrics(races, bets) {
  bets = bets.slice().sort((x, y) => x.id.localeCompare(y.id));
  let stake = 0, ret = 0, hits = 0, cum = 0, peak = 0, dd = 0, lose = 0, maxLose = 0;
  const byBand = {}, byPts = {}, byVenue = {}, daily = {};
  for (const b of bets) {
    const hitSt = b.st[b.res.order] || 0, g = hitSt * b.res.payout / 100;
    stake += b.tot; ret += g; if (g > 0) { hits++; lose = 0; } else { lose++; maxLose = Math.max(maxLose, lose); }
    cum += g - b.tot; peak = Math.max(peak, cum); dd = Math.max(dd, peak - cum);
    for (const k of Object.keys(b.st)) { const bd = band(b.odds[k]); const e = byBand[bd] || (byBand[bd] = { stake: 0, ret: 0, pts: 0, hits: 0 }); e.stake += b.st[k]; e.pts++; if (k === b.res.order) { e.ret += g; e.hits++; } }
    const pb = ptsBand(b.n), e2 = byPts[pb] || (byPts[pb] = { bets: 0, stake: 0, ret: 0, hits: 0 }); e2.bets++; e2.stake += b.tot; e2.ret += g; if (g > 0) e2.hits++;
    const e3 = byVenue[b.jcd] || (byVenue[b.jcd] = { bets: 0, stake: 0, ret: 0, hits: 0 }); e3.bets++; e3.stake += b.tot; e3.ret += g; if (g > 0) e3.hits++;
    const e4 = daily[b.date] || (daily[b.date] = { bets: 0, stake: 0, ret: 0, hits: 0 }); e4.bets++; e4.stake += b.tot; e4.ret += g; if (g > 0) e4.hits++;
  }
  return { races, bets: bets.length, skipRate: races ? 1 - bets.length / races : 0, hits, hitRate: bets.length ? hits / bets.length : 0, stake, ret, roi: stake ? ret / stake : 0, profit: ret - stake, maxDD: dd, maxLose, avgPts: bets.length ? bets.reduce((s, b) => s + b.n, 0) / bets.length : 0, byBand, byPts, byVenue, daily };
}
const newBets = (list, cfg) => {
  const out = [];
  for (const x of list) { const z = ANA2.analyze(x.inp, cfg); if (!z.bet) continue; out.push({ date: x.date, id: x.id, jcd: x.jcd, st: z.bet.st, tot: z.bet.tot, n: z.bet.keys.length, odds: x.inp.odds, res: x.res, hitP: z.bet.hitP }); }
  return out;
};
const oldBets = (list, key) => {
  const out = [];
  for (const x of list) {
    const o = x[key]; if (!o || !o.keys || !o.keys.length || !o.keys.every(k => x.inp.odds[k])) continue;
    const S = o.st ? { st: o.st, tot: o.tot } : evenSplit(o.keys, x.inp.odds);
    out.push({ date: x.date, id: x.id, jcd: x.jcd, st: S.st, tot: S.tot, n: o.keys.length, odds: x.inp.odds, res: x.res });
  }
  return out;
};

// 買い方の基準は学習期間だけで決める：学習期間を前半・後半に分け、悪いほうの回収率が一番高いもの（たまたま良かった線を選ばないため）
const base = { ...ANA2.DEFAULT, fitted: true, a: FIT.a, b: FIT.b };
const half = train.length ? train[Math.floor(train.length / 2)].date : SPLIT;
const trA = train.filter(x => x.date < half), trB = train.filter(x => x.date >= half);
const grid = [];
for (const ev of [1.0, 1.1, 1.2, 1.3, 1.5, 1.7, 2.0]) for (const maxPts of [3, 5, 8, 12, 20]) for (const minHit of [0, 0.03, 0.06]) {
  const cfg = { ...base, ev, maxPts, minHit };
  const A = metrics(trA.length, newBets(trA, cfg)), Bm = metrics(trB.length, newBets(trB, cfg)), T = metrics(train.length, newBets(train, cfg));
  grid.push({ ev, maxPts, minHit, score: (A.bets >= 15 && Bm.bets >= 15) ? Math.min(A.roi, Bm.roi) : -1, trA: { bets: A.bets, roi: A.roi }, trB: { bets: Bm.bets, roi: Bm.roi }, train: { bets: T.bets, hits: T.hits, roi: T.roi, profit: T.profit } });
}
grid.sort((x, y) => y.score - x.score || y.train.profit - x.train.profit);
const pick = grid[0];
const CFG = { ...base, ev: pick.ev, maxPts: pick.maxPts, minHit: pick.minHit };
const trainOk = pick.score >= 1.0;   // 学習期間の前半・後半とも100%を超える基準があったか
log('選んだ基準（学習期間）', pick);

// ---------------------------------------------------------------- 12/6 池予想の穴 × 校正した確率
// 池予想の穴の組み方（当たれば5〜15倍・6点以内・1着1〜2艇／2着・3着1〜5艇のフォーメーション）はそのまま、確率だけ校正したものに替える
//  A：校正した確率で期待値の目安（見込み×当たったときの倍率）が一番高い形を選び直し、目安 t 以上だけ買う
//  B：今の池予想の穴が選んだ形のまま、校正した確率で目安を計算し直して t 以上だけ買う（ふるいとして使う）
// t は学習期間だけで決める（前半・後半の悪いほうの回収率が一番高いもの）
const FORMS = (() => { const subs = (mn, mx) => { const out = []; for (let m = 1; m < 64; m++) { const x = [0, 1, 2, 3, 4, 5].filter(i => m >> i & 1); if (x.length >= mn && x.length <= mx) out.push(x); } return out; };
  const seen = new Set(), L = []; for (const F1 of subs(1, 2)) for (const F2 of subs(1, 5)) for (const F3 of subs(1, 5)) { const ks = []; for (const x of F1) for (const y of F2) for (const z of F3) if (x !== y && y !== z && x !== z) ks.push(`${x + 1}-${y + 1}-${z + 1}`);
    if (!ks.length || ks.length > 6) continue; const key = ks.slice().sort().join(','); if (seen.has(key)) continue; seen.add(key); L.push(ks); } return L; })();
const calOf = (x, fit) => { prep(x); return x.__mk ? ANA2.blend(x.__ai, x.__mk, fit.a, fit.b) : null; };
function ikeCalA(list, fit, t) {
  const out = [];
  for (const x of list) { const cal = calOf(x, fit); if (!cal) continue; const o = x.inp.odds; let bb = null;
    for (const ks of FORMS) { let p = 0, inv = 0, ok = true; for (const k of ks) { const v = o[k]; if (!v) { ok = false; break; } p += cal[ANA2.IDX[k]]; inv += 1 / v; } if (!ok) continue;
      const mult = 1 / inv; if (mult < 5 || mult > 15) continue; const ev = p * mult; if (!bb || ev > bb.ev) bb = { ks, ev }; }
    if (!bb || bb.ev < t) continue; const S = evenSplit(bb.ks, o); out.push({ date: x.date, id: x.id, jcd: x.jcd, st: S.st, tot: S.tot, n: bb.ks.length, odds: o, res: x.res, ev: bb.ev }); }
  return out;
}
function ikeCalB(list, fit, t) {
  const out = [];
  for (const x of list) { const f = x.o1; if (!f) continue; const cal = calOf(x, fit); if (!cal) continue; const o = x.inp.odds;
    if (!f.keys.every(k => o[k])) continue; const p = f.keys.reduce((s, k) => s + cal[ANA2.IDX[k]], 0), mult = 1 / f.keys.reduce((s, k) => s + 1 / o[k], 0), ev = p * mult;
    if (ev < t) continue; out.push({ date: x.date, id: x.id, jcd: x.jcd, st: f.st, tot: f.tot, n: f.keys.length, odds: o, res: x.res, ev }); }
  return out;
}
const pickT = fn => { const g = [0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.5].map(t => { const A = metrics(trA.length, fn(trA, FIT, t)), Bm = metrics(trB.length, fn(trB, FIT, t)), T = metrics(train.length, fn(train, FIT, t)), V = metrics(test.length, fn(test, FIT, t));
  return { t, score: (A.bets >= 10 && Bm.bets >= 10) ? Math.min(A.roi, Bm.roi) : -1, trA: [A.bets, A.hits, +A.roi.toFixed(3)], trB: [Bm.bets, Bm.hits, +Bm.roi.toFixed(3)], train: [T.bets, T.hits, +T.roi.toFixed(3)], test: [V.bets, V.hits, +V.roi.toFixed(3), Math.round(V.profit)] }; });
  const best = g.slice().sort((x, y) => y.score - x.score || x.t - y.t)[0]; return { best, grid: g }; };
const IKA = pickT(ikeCalA), IKB = pickT(ikeCalB);
log('池×校正A', IKA.best, '池×校正B', IKB.best);
// ---------------------------------------------------------------- 検証期間の成績（ここで初めて検証期間を見る）
const strip = m => { const { daily, ...rest } = m; return { ...rest, daily }; };
const methods = {
  new: { name: '新・穴（検証中）', train: strip(metrics(train.length, newBets(train, CFG))), test: strip(metrics(test.length, newBets(test, CFG))) },
  ike: { name: '既存：池予想の穴（5〜15倍・6点以内・目安3.0）', train: strip(metrics(train.length, oldBets(train, 'o1'))), test: strip(metrics(test.length, oldBets(test, 'o1'))) },
  aiana: { name: '既存：穴予想AI（全部100倍以上・6点以内、全レースに当てはめ）', train: strip(metrics(train.length, oldBets(train, 'o2'))), test: strip(metrics(test.length, oldBets(test, 'o2'))) },
  ikeCalA: { name: `池予想の穴×校正（形を選び直す・目安${IKA.best.t}以上）`, train: strip(metrics(train.length, ikeCalA(train, FIT, IKA.best.t))), test: strip(metrics(test.length, ikeCalA(test, FIT, IKA.best.t))), grid: IKA.grid },
  ikeCalB: { name: `池予想の穴×校正（今の形のまま・目安${IKB.best.t}以上だけ）`, train: strip(metrics(train.length, ikeCalB(train, FIT, IKB.best.t))), test: strip(metrics(test.length, ikeCalB(test, FIT, IKB.best.t))), grid: IKB.grid },
  form: { name: '既存：予想タブの穴フォーメーション（見込み10%の最少点数、平均約3点）', train: strip(metrics(train.length, oldBets(train, 'o3'))), test: strip(metrics(test.length, oldBets(test, 'o3'))) },
};
// 12/6 先の期間（12/6〜）：前もって決めた4つだけを比べる。どれも基準は学習期間（11/12〜26）で決めたまま固定
//  ike＝今の池予想の穴／new＝新・穴／new200＝新・穴で200倍を超える目を除く（12/6に決めた唯一の追加の候補）／ikeCalB は学習期間で線を選べなかったので外す
const CFG200 = { ...CFG, maxOdds: 200 };
methods.new200 = { name: '新・穴（200倍を超える目を除く・12/6〜の先の期間で確かめる）', train: strip(metrics(train.length, newBets(train, CFG200))), test: strip(metrics(test.length, newBets(test, CFG200))) };
for (const [k, fn] of [['ike', l => oldBets(l, 'o1')], ['new', l => newBets(l, CFG)], ['new200', l => newBets(l, CFG200)], ['aiana', l => oldBets(l, 'o2')], ['form', l => oldBets(l, 'o3')]]) methods[k].fwd = strip(metrics(fwd.length, fn(fwd)));
// 点数を増やした・減らした場合（ほかの基準は同じ）
const ptsCompare = [3, 5, 8, 12, 20, 30].map(maxPts => { const c = { ...CFG, maxPts }; const T = metrics(train.length, newBets(train, c)), V = metrics(test.length, newBets(test, c)); return { maxPts, train: { bets: T.bets, hits: T.hits, roi: T.roi, profit: T.profit, avgPts: T.avgPts }, test: { bets: V.bets, hits: V.hits, roi: V.roi, profit: V.profit, avgPts: V.avgPts } }; });
// 期待値の基準を変えた場合（検証期間・参考）
const evCompare = [1.0, 1.2, 1.5, 2.0].map(ev => { const V = metrics(test.length, newBets(test, { ...CFG, ev })); return { ev, bets: V.bets, hits: V.hits, roi: V.roi, profit: V.profit }; });

// 確率の校正の確かさ（検証期間）：1レースの対数損失と、オッズ帯・確率帯ごとの「予測の合計」と「実際の的中数」
function calib(list, cfg) {
  const L = { ai: 0, mk: 0, cal: 0, n: 0 }, byOdds = {}, byP = {};
  const pb = p => p < 0.005 ? '0.5%未満' : p < 0.01 ? '0.5〜1%' : p < 0.02 ? '1〜2%' : p < 0.05 ? '2〜5%' : p < 0.1 ? '5〜10%' : p < 0.2 ? '10〜20%' : '20%以上';
  for (const x0 of list) {
    const x = prep(x0); if (!x.__mk || x.__win == null) continue;
    const cal = ANA2.blend(x.__ai, x.__mk, cfg.a, cfg.b);
    L.ai -= Math.log(Math.max(x.__ai[x.__win], 1e-7)); L.mk -= Math.log(x.__mk[x.__win]); L.cal -= Math.log(cal[x.__win]); L.n++;
    ANA2.KEYS.forEach((k, i) => {
      const o = x.inp.odds[k]; if (!o) return; const w = i === x.__win ? 1 : 0;
      const b = byOdds[band(o)] || (byOdds[band(o)] = { combos: 0, ai: 0, mk: 0, cal: 0, actual: 0 }); b.combos++; b.ai += x.__ai[i]; b.mk += x.__mk[i]; b.cal += cal[i]; b.actual += w;
      for (const [nm, arr] of [['ai', x.__ai], ['cal', cal]]) { const key = nm + '|' + pb(arr[i]); const e = byP[key] || (byP[key] = { model: nm, bin: pb(arr[i]), combos: 0, pred: 0, actual: 0 }); e.combos++; e.pred += arr[i]; e.actual += w; }
    });
  }
  return { logloss: { ai: L.ai / L.n, market: L.mk / L.n, calibrated: L.cal / L.n, races: L.n }, byOdds, byP: Object.values(byP) };
}
const calTest = calib(test, CFG);

// 本番用（画面）の設定：校正は全期間で決め直す。買い方の基準は学習期間で決めたもの
const FIT_ALL = ANA2.fit(samples(rows));
const live = { version: 1, fitted: true, trainOk, a: FIT_ALL.a, b: FIT_ALL.b, minOdds: CFG.minOdds, ev: CFG.ev, maxPts: CFG.maxPts, minHit: CFG.minHit, minP: CFG.minP, budget: CFG.budget, minConf: CFG.minConf, oddsMaxAge: CFG.oddsMaxAge,
  fittedOn: `${dates[0].slice(4, 6)}/${dates[0].slice(6)}〜${dates[dates.length - 1].slice(4, 6)}/${dates[dates.length - 1].slice(6)}`, generatedAt: new Date().toISOString() };

const T = methods.new.test;
const fmt = d => `${+d.slice(4, 6)}/${+d.slice(6)}`;
const bt = {
  generatedAt: new Date().toISOString(),
  train: { from: fmt(train[0]?.date || SPLIT), to: fmt(train[train.length - 1]?.date || SPLIT), races: train.length },
  test: { from: fmt(test[0]?.date || SPLIT), to: fmt(test[test.length - 1]?.date || SPLIT), races: test.length },
  fwd: { from: fmt(FWD), to: fwd.length ? fmt(fwd[fwd.length - 1].date) : '-', races: fwd.length, days: new Set(fwd.map(x => x.date)).size },
  versions, fitTrain: FIT, fitAll: FIT_ALL, chosen: { ev: CFG.ev, maxPts: CFG.maxPts, minHit: CFG.minHit, minOdds: CFG.minOdds, trainOk }, grid: grid.slice(0, 15),
  methods, ptsCompare, evCompare, calibration: calTest,
  testBets: newBets(test, CFG).map(b => ({ id: b.id, keys: Object.keys(b.st), tot: b.tot, hitP: +b.hitP.toFixed(4), order: b.res.order, payout: b.res.payout, ret: (b.st[b.res.order] || 0) * b.res.payout / 100 })),
  summary: (trainOk ? '' : '【注意】学習期間で前半・後半とも回収率100%を超える基準が見つからなかった（一番ましな基準で検証）。') + `検証期間（${fmt(test[0]?.date || SPLIT)}〜、学習に使っていない${new Set(test.map(x => x.date)).size}日・${test.length}R）：${T.bets}R購入・的中${T.hits}・回収率${(T.roi * 100).toFixed(0)}%・純利益${Math.round(T.profit).toLocaleString()}円（シミュレーション）`,
  note: '締切の約1分前のオッズで計算。実際に買うと自分の購入でオッズが下がる分は入っていない。AIの重みと選手の成績は、各日の0時より前に保存された版を使用。',
};
fs.writeFileSync(path.join(DOCS, 'ana2_backtest.json'), JSON.stringify(bt));
fs.writeFileSync(path.join(DOCS, 'ana2_model.json'), JSON.stringify(live, null, 1));
log('書き出し完了', bt.summary);
