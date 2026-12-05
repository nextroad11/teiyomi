/* 穴（検証中）エンジン ana2 —— 12/5 指示書「穴レース予想エンジン全面改修」
 *
 * 考え方
 *  - AIの3連単120通りの確率は、高い配当の目ほど高く出すぎる（100倍以上の帯で見込み8.7%→実際2.9%）。
 *    そこで、AIの確率と締切前オッズから出した「人気の確率」を混ぜて、120通りの確率を作り直す（校正）。
 *      log p = a・log(AIの確率) + b・log(人気の確率)  → 120通りの合計が1になるようにそろえる
 *    a・b は「学習に使う期間」のレースで、実際の着順が一番よく当たるように決める（バックテストでは検証期間は使わない）。
 *  - 買い目は点数を決めない。120通りすべての「校正した確率 × オッズ（＝期待値）」を見て、
 *    目標オッズ（50倍）以上・期待値が基準以上の目だけを、確率の高い順に上限まで選ぶ。
 *  - データが足りない・オッズが古い・信頼度が低いときは NO BET。
 *  - 1レースの上限は10,000円。負けたあとに金額を増やす仕組みはない（毎回同じ上限）。自動投票はしない。
 *
 * ブラウザ（docs/index.html）とバックテスト（scraper/ana2_bt.mjs, Node）の両方で同じものを使う。
 */
(function (root) {
  'use strict';
  const KEYS = [];
  for (let a = 1; a <= 6; a++) for (let b = 1; b <= 6; b++) for (let c = 1; c <= 6; c++) if (a !== b && b !== c && a !== c) KEYS.push(`${a}-${b}-${c}`);
  const IDX = {}; KEYS.forEach((k, i) => { IDX[k] = i; });

  // 設定の初期値（ana2_model.json があれば上書き）
  const DEFAULT = {
    version: 0, fitted: false, a: 1.0, b: 0.0,
    minOdds: 50,        // 目標オッズ（原則50倍以上）
    maxOdds: 0,         // 12/6 オッズの上限（0＝なし）。校正後も高配当の確率が高すぎるので、先の期間（12/6〜）で200倍までを試す
    ev: 1.3,            // 1点ごとの期待値（校正した確率×オッズ）の基準
    maxPts: 12,         // 点数の上限（固定ではない。条件を満たす目がそれより少なければ少ない点数）
    minHit: 0.0,        // 選んだ目の合計の確率（的中見込み）の下限
    minP: 0.002,        // 1点の確率の下限（これ未満の目は根拠が薄いので選ばない）
    budget: 10000,      // 1レースの上限
    unit: 100,
    minConf: 60,        // 予想信頼度の下限
    oddsMaxAge: 10,     // 締切の何分前より古いオッズは使わない（急変に備え、締切直前に再評価）
  };

  const ln = x => Math.log(Math.max(x, 1e-7));
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));

  // 締切前オッズ → 人気の確率（1/オッズ を合計1にそろえる）。売れていない目はごく小さい確率
  function marketProbs(odds) {
    if (!odds) return null;
    const p = new Float64Array(120); let inv = 0, n = 0;
    KEYS.forEach((k, i) => { const o = odds[k]; if (o && o >= 1) { p[i] = 1 / o; inv += 1 / o; n++; } });
    if (!inv || n < 100) return null;
    for (let i = 0; i < 120; i++) p[i] = p[i] ? p[i] / inv : 1e-5;
    return p;
  }
  function aiArray(ai) { const p = new Float64Array(120); let s = 0; KEYS.forEach((k, i) => { p[i] = Math.max(ai[k] || 0, 0); s += p[i]; }); if (s > 0) for (let i = 0; i < 120; i++) p[i] /= s; return p; }
  function blend(pAi, pMk, a, b) {
    const w = new Float64Array(120); let z = 0;
    for (let i = 0; i < 120; i++) { w[i] = Math.exp(a * ln(pAi[i]) + (pMk ? b * ln(pMk[i]) : 0)); z += w[i]; }
    for (let i = 0; i < 120; i++) w[i] /= z;
    return w;
  }

  // 校正の重み a・b を決める：着順の対数尤度が一番高い組み合わせ（格子で探してから細かく）
  // samples: [{ai: Float64Array(120), mk: Float64Array(120), win: 0..119}]
  function fit(samples) {
    const ll = (a, b) => { let s = 0; for (const x of samples) { let z = 0; for (let i = 0; i < 120; i++) z += Math.exp(a * ln(x.ai[i]) + b * ln(x.mk[i])); s += a * ln(x.ai[x.win]) + b * ln(x.mk[x.win]) - Math.log(z); } return s; };
    let best = { a: 1, b: 0, ll: ll(1, 0) };
    for (let a = 0; a <= 1.6001; a += 0.1) for (let b = 0; b <= 1.6001; b += 0.1) { const v = ll(a, b); if (v > best.ll) best = { a, b, ll: v }; }
    for (let step = 0.05; step >= 0.0124; step /= 2) {
      let moved = true;
      while (moved) { moved = false; for (const [da, db] of [[step, 0], [-step, 0], [0, step], [0, -step]]) { const a = best.a + da, b = best.b + db; if (a < 0 || b < 0) continue; const v = ll(a, b); if (v > best.ll + 1e-9) { best = { a, b, ll: v }; moved = true; } } }
    }
    const n = samples.length || 1;
    return { a: +best.a.toFixed(3), b: +best.b.toFixed(3), ll: best.ll / n, llAi: ll(1, 0) / n, llMk: ll(0, 1) / n, n: samples.length };
  }

  const kimOf = c => c === 1 ? '逃げ' : c === 2 ? '差し' : 'まくり・まくり差し';
  const pc = p => (p * 100).toFixed(p >= 0.1 ? 0 : 1) + '%';

  // 1レースの判定
  // input: {boats:[{waku,course,name,cls,st,exTime,exRank,f,footGrade,tags:[[cls,text]]}], ai:{k:p}, odds:{k:o}|null, oddsAt, deadlineAt,
  //         hasEx, late, wind:{speed,text}|null, wave}
  function analyze(input, cfg) {
    const P = Object.assign({}, DEFAULT, cfg || {});
    const out = { issues: [], noBet: [], cfg: P };
    const B = (input.boats || []).slice().sort((x, y) => x.waku - y.waku);
    if (B.length !== 6) { out.noBet.push('6艇そろっていない（欠場の可能性）'); return out; }
    const pAi = aiArray(input.ai || {});
    const pMk = marketProbs(input.odds);
    // データの確認
    let conf = 100; const confWhy = [];
    if (!input.hasEx) { conf -= 35; confWhy.push('展示タイムがまだない'); out.issues.push('展示タイムがまだ入っていない（直前情報が入ると変わる）'); }
    if (!pMk) { conf -= 40; confWhy.push('締切前オッズがない'); out.noBet.push('締切前オッズがまだない（オッズが入ってから判定）'); }
    let age = null;
    if (pMk && input.oddsAt && input.deadlineAt) {
      age = (Date.parse(input.deadlineAt) - Date.parse(input.oddsAt)) / 60000;
      if (age > P.oddsMaxAge) { conf -= 25; confWhy.push(`オッズが締切の${Math.round(age)}分前のもの`); out.noBet.push(`オッズが締切の${Math.round(age)}分前のもの。急に変わることがあるので、締切${P.oddsMaxAge}分前以降のオッズで判定し直す`); }
    }
    if (!P.fitted) { conf -= 25; confWhy.push('校正がまだ（検証前）'); out.issues.push('確率の校正がまだ（AIの確率をそのまま使っている）'); }
    if (input.late) { conf -= 15; confWhy.push('出走表が締切のあとに入った'); out.noBet.push('出走表が締切のあとに入ったレース'); }
    const ws = input.wind && input.wind.speed, wv = input.wave;
    if ((ws != null && ws >= 7) || (wv != null && wv >= 7)) { conf -= 10; confWhy.push('強風・高波'); out.issues.push(`風${ws ?? '-'}m・波${wv ?? '-'}cm（荒れた水面は予想が外れやすい）`); }
    // AIと人気のずれが大きすぎるとき（AIが知らない情報があるかもしれない）
    let kl = null;
    if (pMk) { kl = 0; for (let i = 0; i < 120; i++) kl += pAi[i] * Math.log(Math.max(pAi[i], 1e-9) / pMk[i]); if (kl > 0.8) { conf -= 15; confWhy.push('AIと人気の見方が大きく違う'); out.issues.push('AIと人気の見方が大きく違う（AIが知らない情報があるかもしれない）'); } }
    conf = clamp(Math.round(conf), 0, 100);
    out.confidence = { score: conf, label: conf >= 75 ? '高い' : conf >= 60 ? 'ふつう' : '低い', why: confWhy };

    const p = pMk ? blend(pAi, pMk, P.a, P.b) : pAi;
    out.probs = {}; KEYS.forEach((k, i) => { out.probs[k] = p[i]; });
    // 各艇の評価（校正した確率で1着・2着以内・3着以内）
    const head = [0, 0, 0, 0, 0, 0, 0], in2 = [0, 0, 0, 0, 0, 0, 0], in3 = [0, 0, 0, 0, 0, 0, 0], headAi = [0, 0, 0, 0, 0, 0, 0], headMk = [0, 0, 0, 0, 0, 0, 0];
    KEYS.forEach((k, i) => { const [x, y, z] = k.split('-').map(Number); head[x] += p[i]; in2[x] += p[i]; in2[y] += p[i]; in3[x] += p[i]; in3[y] += p[i]; in3[z] += p[i]; headAi[x] += pAi[i]; if (pMk) headMk[x] += pMk[i]; });
    out.one = { win: head[1], in2: in2[1], in3: in3[1] };
    // 荒れやすさ（予想信頼度とは別）：1号艇が1着を外す確率と、50倍以上で決まる確率
    let p50 = 0; if (input.odds) KEYS.forEach((k, i) => { const o = input.odds[k]; if (o && o >= P.minOdds) p50 += p[i]; });
    const are = 1 - head[1];
    out.rough = { notWin1: are, p50: input.odds ? p50 : null, label: are >= 0.62 ? '荒れやすい' : are >= 0.48 ? 'やや荒れ' : '堅め' };
    out.boats = B.map(b => ({ waku: b.waku, name: b.name, cls: b.cls, course: b.course, st: b.st, exTime: b.exTime, exRank: b.exRank, foot: b.footGrade, f: b.f,
      win: head[b.waku], in2: in2[b.waku], in3: in3[b.waku], winAi: headAi[b.waku], winMk: pMk ? headMk[b.waku] : null,
      plus: (b.tags || []).filter(t => t[0] === 'plus').map(t => t[1]), minus: (b.tags || []).filter(t => t[0] === 'minus').map(t => t[1]) }));

    // 展開シナリオ：1着の艇ごと（1号艇の逃げは必ず入れて比べる）
    const byCourse = {}; B.forEach(b => { byCourse[b.course] = b; });
    const b1 = B.find(b => b.waku === 1);
    const sc = [];
    for (const b of B) {
      const pr = head[b.waku]; if (b.waku !== 1 && pr < 0.04) continue;
      const c = b.course, inner = byCourse[c - 1];
      const basis = [], ok = [], ng = [];
      if (b.footGrade && /[SA]/.test(b.footGrade)) basis.push(`足の評価${b.footGrade}`);
      if (b.exRank === 1) basis.push('展示タイム1位'); else if (b.exRank === 2) basis.push('展示タイム2位');
      basis.push(...(b.tags || []).filter(t => t[0] === 'plus').map(t => t[1]).slice(0, 3));
      const mk = pMk ? headMk[b.waku] : null;
      if (mk != null) basis.push(`1着の確率 ${pc(pr)}（人気は${pc(mk)}）`);
      if (c === 1) {
        ok.push(`スタートで後れない（平均ST ${b.st != null ? b.st.toFixed(2) : '-'}）`, '先に1マークを回る');
        ng.push('2コースの差し、3コースより外のまくりが入る');
        if (b.minus) { /* noop */ }
      } else {
        if (inner && b.st != null && inner.st != null) {
          const d = inner.st - b.st;
          (d > 0 ? basis : ng).push(`平均STが内（${inner.waku}号艇）より${Math.abs(d).toFixed(2)}${d > 0 ? '速い' : '遅い'}`);
        }
        ok.push(c === 2 ? '1号艇のターンが膨らむ／スタートで後れる' : `スタートで内の艇より先に出る（${kimOf(c)}）`);
        ng.push(`1号艇が先に回って逃げる（1号艇1着 ${pc(head[1])}）`);
      }
      (b.tags || []).filter(t => t[0] === 'minus').slice(0, 2).forEach(t => ng.push(t[1]));
      const tops = KEYS.map((k, i) => [k, p[i]]).filter(([k]) => +k[0] === b.waku).sort((x, y) => y[1] - x[1]).slice(0, 3);
      sc.push({ waku: b.waku, course: c, kim: kimOf(c), p: pr, basis, ok, ng, tops });
    }
    sc.sort((x, y) => y.p - x.p);
    out.scenarios = sc;

    // 120通りの評価
    const cand = KEYS.map((k, i) => { const o = input.odds ? input.odds[k] : null; return { k, p: p[i], pAi: pAi[i], pMk: pMk ? pMk[i] : null, o, ev: o ? p[i] * o : null }; });
    cand.forEach(c => {
      if (!c.o) c.why = 'オッズなし';
      else if (c.o < P.minOdds) c.why = c.ev >= P.ev ? `${P.minOdds}倍未満（期待値${c.ev.toFixed(2)}は足りるが目標オッズ未満）` : `${P.minOdds}倍未満・期待値${c.ev.toFixed(2)}`;
      else if (P.maxOdds && c.o > P.maxOdds) c.why = `${P.maxOdds}倍超（高配当は校正後も確率が高すぎるので除く）`;
      else if (c.p < P.minP) c.why = `確率${pc(c.p)}（低すぎて根拠が薄い）`;
      else if (c.ev < P.ev) c.why = `期待値${c.ev.toFixed(2)}（基準${P.ev}未満）`;
      else c.ok = true;
    });
    out.cands = cand;
    let pick = cand.filter(c => c.ok).sort((x, y) => y.p - x.p);
    const over = pick.length > P.maxPts ? pick.slice(P.maxPts) : [];
    pick = pick.slice(0, P.maxPts);
    over.forEach(c => { c.ok = false; c.why = `条件は満たすが${P.maxPts}点の上限を超えた`; });
    const hit = pick.reduce((s, c) => s + c.p, 0);
    if (!pick.length) out.noBet.push(`${P.minOdds}倍以上で期待値${P.ev}以上の目がない`);
    else if (hit < P.minHit) out.noBet.push(`選べる目の的中見込みが${pc(hit)}（${pc(P.minHit)}未満）`);
    if (conf < P.minConf) out.noBet.push(`予想信頼度が${conf}（${P.minConf}未満）：${confWhy.join('・')}`);
    out.pick = pick.map(c => c.k);
    out.hitP = hit;
    if (out.noBet.length || !pick.length) { out.bet = null; return out; }
    // 金額：上限の中で、確率に比例して配分（100円単位・最低100円）
    const st = {}; let tot = 0;
    for (const c of pick) { st[c.k] = Math.max(P.unit, Math.floor(P.budget * c.p / hit / P.unit) * P.unit); tot += st[c.k]; }
    while (tot > P.budget) { const k = pick.map(c => c.k).sort((x, y) => st[y] - st[x])[0]; if (st[k] <= P.unit) break; st[k] -= P.unit; tot -= P.unit; }
    const er = pick.reduce((s, c) => s + st[c.k] * c.o * c.p, 0);
    out.bet = { keys: pick.map(c => c.k), st, tot, hitP: hit, expRet: er / tot, minRet: Math.min(...pick.map(c => st[c.k] * c.o)) / tot, maxRet: Math.max(...pick.map(c => st[c.k] * c.o)) / tot };
    return out;
  }

  const API = { KEYS, IDX, DEFAULT, marketProbs, aiArray, blend, fit, analyze };
  if (typeof module !== 'undefined' && module.exports) module.exports = API; else root.ANA2 = API;
})(typeof window !== 'undefined' ? window : globalThis);
