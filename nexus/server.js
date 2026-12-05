'use strict';
// 艇読みAI の NEXUS 用 問い合わせ口（読み取り専用・GET のみ）。
// 購入・投票・送金の口はありません。予想は参考情報で、的中や利益を約束するものではありません。
// 秘密（NEXUS_LINK_TOKEN・APP_PASS）は環境変数だけから読みます。コード・ログ・GitHub には書きません。
//
// 環境変数
//   NEXUS_LINK_TOKEN  必須。Authorization: Bearer <これ> と一致しないと 401
//   APP_PASS          予想を作るのに必要（学習結果の合言葉）。無いと予想は作らず status は degraded
//   PORT              待ち受けポート（既定 8080）
//   STORE_PATH        予想の記録ファイル（既定 ./nexus-store.jsonl）。一度書いた予想は書き換えない。消えないディスクに置くこと
//   DATA_DIR          data ブランチを置いたフォルダ（指定するとそこから読む。無ければ GitHub の data ブランチから読む）
//   GITHUB_TOKEN      任意。GitHub から読むときの回数制限をゆるめる
//   NEXUS_WORKER      '0' で予想作りを止める（テスト用）
const http = require('http');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const APP = 'teiyomi';
const BET_TYPE = '3連単';
const LEAD_MIN = 4;                 // 締切の何分前に予想を作って記録するか（展示・締切前オッズがそろうころ）
const DISCLAIMER = '予想は参考情報です。的中や利益を約束するものではありません。舟券の購入はご自身の判断と責任で行ってください。';
const VENUES = { 1: '桐生', 2: '戸田', 3: '江戸川', 4: '平和島', 5: '多摩川', 6: '浜名湖', 7: '蒲郡', 8: '常滑', 9: '津', 10: '三国', 11: 'びわこ', 12: '住之江', 13: '尼崎', 14: '鳴門', 15: '丸亀', 16: '児島', 17: '宮島', 18: '徳山', 19: '下関', 20: '若松', 21: '芦屋', 22: '福岡', 23: '唐津', 24: '大村' };
const KIND = {
  ai: { note: '艇読みAIの本線（3連単の確率から、的中見込み30%に届く一番少ない点数のフォーメーション）', factors: ['選手の級別・勝率', 'コース別の成績', 'モーター', 'スタートタイミング'] },
  toku: { note: '特別戦予想（1号艇A1級・ほかにA級3艇以上・1号艇が1着を逃す確率45%以上のレースで、1号艇以外が1着の目をAIの確率順に12点。12点の合成オッズ5倍以上のときだけ）', factors: ['1号艇が1着を逃す確率', '選手の級別', '締切前オッズ（合成オッズ）'] },
  ana: { note: '穴予想（AI）（前日の荒れやすさ上位20%のレースで、1号艇以外が1着の目をAIの確率順に12点。12点の合成オッズ5倍以上のときだけ）', factors: ['荒れやすさ（前日のAI）', '1号艇が1着を逃す確率', '締切前オッズ（合成オッズ）'] },
};

// ---------------------------------------------------------------- データの読み口
function dirSource(dir) {
  return { name: 'dir', async get(name) { const f = path.join(dir, name); try { return JSON.parse(fs.readFileSync(f, 'utf8')); } catch (_) { return null; } } };
}
function githubSource(token) {
  const cache = new Map();   // 同じファイルは60秒まで使い回す
  return {
    name: 'github',
    async get(name) {
      const hit = cache.get(name); if (hit && Date.now() - hit.at < 60000) return hit.v;
      const url = `https://raw.githubusercontent.com/nextroad11/teiyomi/data/${name}?t=${Math.floor(Date.now() / 30000)}`;
      const ctl = new AbortController(); const tm = setTimeout(() => ctl.abort(), 7000);
      try {
        const r = await fetch(url, { headers: token ? { Authorization: `token ${token}` } : {}, signal: ctl.signal });
        const v = r.ok ? await r.json() : null; cache.set(name, { v, at: Date.now() }); return v;
      } catch (_) { return hit ? hit.v : null; } finally { clearTimeout(tm); }
    },
  };
}

// ---------------------------------------------------------------- 予想の記録（追記だけ。書き換えない）
function openStore(file) {
  const byId = new Map();
  try { for (const l of fs.readFileSync(file, 'utf8').split('\n')) { if (!l.trim()) continue; const x = JSON.parse(l); if (!byId.has(x.id)) byId.set(x.id, x); } } catch (_) {}
  return {
    has: id => byId.has(id),
    add(x) { if (byId.has(x.id)) return false; fs.appendFileSync(file, JSON.stringify(x) + '\n'); byId.set(x.id, x); return true; },
    byDate: d => [...byId.values()].filter(x => x.date === d).sort((a, b) => a.start_time.localeCompare(b.start_time) || a.id.localeCompare(b.id)),
    between: (a, b) => [...byId.values()].filter(x => x.date >= a && x.date <= b),
  };
}

// ---------------------------------------------------------------- 日付と時刻
const isoDate = d => `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}`;
const ymd = s => s.replace(/-/g, '');
const validDate = s => /^\d{4}-\d{2}-\d{2}$/.test(s || '') && !isNaN(Date.parse(s + 'T00:00:00Z')) && new Date(s + 'T00:00:00Z').toISOString().slice(0, 10) === s;
const startUtc = (day, hhmm) => { const [h, m] = hhmm.split(':').map(Number); return new Date(Date.UTC(+day.slice(0, 4), +day.slice(4, 6) - 1, +day.slice(6, 8), h - 9, m)).toISOString(); };
const jstDay = (t = Date.now()) => new Date(t + 9 * 3600e3).toISOString().slice(0, 10).replace(/-/g, '');

// ---------------------------------------------------------------- 予想を作って記録する（締切の LEAD_MIN 分前から締切まで）
async function workerTick(ctx) {
  const { engine, store, source } = ctx; const now = ctx.now || Date.now();
  if (!engine || !engine.ready) return 0;
  const day = jstDay(now); const d = await source.get(day + '.json'); if (!d || !Array.isArray(d.races)) return 0;
  const due = r => {
    if (r.cancel || r.result || !r.deadline || r.lateCard) return false;
    const t = Date.parse(startUtc(day, r.deadline)); return now < t && t - now <= LEAD_MIN * 60000 && !['ai', 'toku', 'ana'].every(k => store.has(`${r.id}-${k}`));
  };
  if (!d.races.some(due)) return 0;
  const out = await engine.predictDay(day, d.races, due);
  const created = new Date(ctx.now || Date.now()).toISOString(); let n = 0;   // 作り終えた時刻（テストでは指定した時刻）
  for (const x of out) {
    const r = d.races.find(q => q.id === x.id); const st = startUtc(day, r.deadline);
    if (Date.parse(created) >= Date.parse(st)) continue;   // 発走（締切）を過ぎてから作った予想は記録しない
    for (const k of x.kinds) {
      const id = `${x.id}-${k.kind}`; if (store.has(id)) continue;
      const conf = Math.max(0, Math.min(100, Math.round((k.p || 0) * 100)));
      const notes = [KIND[k.kind].note];
      if (k.mult) notes.push(`12点の合成オッズ ${k.mult.toFixed(1)}倍（${k.od || '締切前'}）`);
      notes.push(x.exhib ? '展示のデータを使っています。' : '展示のデータがそろう前の予想です。');
      notes.push('自信度はAIが見込む的中確率（%）です。AIの確率は高く出やすく、実際の的中率はこれより低くなることがあります。');
      store.add({
        id, date: isoDate(day), venue: r.venue || VENUES[r.jcd] || String(r.jcd), race: r.rno, start_time: st,
        bet_type: BET_TYPE, picks: k.keys.slice(), confidence: conf, factors: KIND[k.kind].factors.concat(x.exhib ? ['展示タイム・オリジナル展示'] : []),
        model_version: engine.modelVersion, created_at: created, note: notes.join(' '), disclaimer: DISCLAIMER,
      }); n++;
    }
  }
  return n;
}

// ---------------------------------------------------------------- 問い合わせ口
function createServer(ctx) {
  const token = ctx.token;
  const send = (res, code, obj) => {
    let body = JSON.stringify(obj);
    if (Buffer.byteLength(body) > 1000000) { code = 413; body = JSON.stringify({ error: { code: 'too_large', message: '返す内容が1MBを超えます。期間を短くしてください。' } }); }
    res.writeHead(code, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' }); res.end(body);
  };
  const err = (res, code, c, m) => send(res, code, { error: { code: c, message: m } });
  const authed = req => {
    const h = req.headers.authorization || ''; const m = h.match(/^Bearer (.+)$/);
    if (!token || !m) return false;
    const a = Buffer.from(m[1]), b = Buffer.from(token);
    return a.length === b.length && crypto.timingSafeEqual(a, b);
  };
  return http.createServer(async (req, res) => {
    const tm = setTimeout(() => { if (!res.headersSent) err(res, 503, 'timeout', '10秒以内に返せませんでした。少し待ってからもう一度試してください。'); }, 9500);
    try {
      const u = new URL(req.url, 'http://x');
      if (!u.pathname.startsWith('/nexus/v1/')) return err(res, 404, 'not_found', 'その口はありません。');
      if (!authed(req)) return err(res, 401, 'unauthorized', 'トークンがないか、正しくありません。');
      if (req.method !== 'GET') return err(res, 405, 'method_not_allowed', '読み取り専用です（GET だけ使えます）。');
      const p = u.pathname;
      if (p === '/nexus/v1/status') {
        const d = await ctx.source.get(jstDay() + '.json');
        const upd = d && d.updated ? new Date(d.updated).toISOString() : null;
        const fresh = upd && Date.now() - Date.parse(upd) < 30 * 60000;
        const status = !ctx.engine || !ctx.engine.ready ? 'degraded' : (d && !fresh ? 'degraded' : 'ok');
        return send(res, 200, { app: APP, version: ctx.engine ? ctx.engine.modelVersion : `teiyomi-app${ctx.appVersion || '0'}`, status, updated_at: upd || new Date().toISOString() });
      }
      if (p === '/nexus/v1/predictions') {
        const date = u.searchParams.get('date');
        if (!validDate(date)) return err(res, 400, 'bad_request', 'date は YYYY-MM-DD で指定してください。');
        return send(res, 200, ctx.store.byDate(date));
      }
      if (p === '/nexus/v1/results') {
        const from = u.searchParams.get('from'), to = u.searchParams.get('to');
        if (!validDate(from) || !validDate(to) || from > to) return err(res, 400, 'bad_request', 'from・to は YYYY-MM-DD で、from は to 以前にしてください。');
        if ((Date.parse(to) - Date.parse(from)) / 864e5 > 62) return err(res, 400, 'bad_request', '期間は62日以内にしてください。');
        const preds = ctx.store.between(from, to); const out = [];
        const days = [...new Set(preds.map(x => x.date))];
        for (const day of days) {
          const d = await ctx.source.get(ymd(day) + '.json'); if (!d || !Array.isArray(d.races)) continue;
          for (const x of preds.filter(q => q.date === day)) {
            const rid = x.id.replace(/-(ai|toku|ana)$/, ''); const r = d.races.find(q => q.id === rid); const res0 = r && r.result;
            if (!res0 || !res0.order) continue;   // まだ結果が出ていないレースは入れない
            out.push({ id: x.id, result: res0.order, hit: x.picks.includes(res0.order), payout_per_100_yen: Number.isInteger(res0.payout) ? res0.payout : (res0.payout != null ? Math.round(res0.payout) : null) });
          }
        }
        return send(res, 200, out);
      }
      if (p === '/nexus/v1/meta') {
        return send(res, 200, {
          app: APP, sport: '競艇（ボートレース）', venues: Object.values(VENUES), bet_types: [BET_TYPE],
          kinds: Object.entries(KIND).map(([k, v]) => ({ id_suffix: '-' + k, description: v.note })),
          method: '出走表（選手の級別・勝率・コース別成績・モーター・スタートタイミング）と、展示・オリジナル展示のデータから、AIが3連単120通りの確率を出します。締切の約4分前に、その時点のデータと締切前オッズで予想を作って記録し、あとから書き換えません。',
          model_version: ctx.engine ? ctx.engine.modelVersion : null,
          data_sources: ['ボートレース振興会の公式データ（出走表・結果・オッズ）', 'BOATCAST（展示・オリジナル展示）'],
          time_note: 'start_time は締切予定時刻（UTC）です。',
          disclaimer: DISCLAIMER,
        });
      }
      return err(res, 404, 'not_found', 'その口はありません。');
    } catch (e) {
      if (!res.headersSent) err(res, 500, 'internal', '中でエラーが起きました。');
    } finally { clearTimeout(tm); }
  });
}

async function main() {
  const token = process.env.NEXUS_LINK_TOKEN;
  if (!token) { console.error('NEXUS_LINK_TOKEN が未設定です'); process.exit(1); }
  const source = process.env.DATA_DIR ? dirSource(process.env.DATA_DIR) : githubSource(process.env.GITHUB_TOKEN);
  const store = openStore(process.env.STORE_PATH || path.join(process.cwd(), 'nexus-store.jsonl'));
  let engine = null;
  try { engine = await require('./engine').createEngine({ source, appPass: process.env.APP_PASS }); }
  catch (e) { console.error('予想エンジンを起動できませんでした（予想は作らず、ほかの口は動かします）'); }
  const ctx = { token, source, store, engine };
  createServer(ctx).listen(+process.env.PORT || 8080, () => console.log('NEXUS 用の口を起動しました'));
  if (process.env.NEXUS_WORKER !== '0') {
    const tick = () => workerTick({ engine, store, source }).catch(() => {});
    setInterval(tick, 60000); tick();
  }
}
if (require.main === module) main();
module.exports = { createServer, openStore, dirSource, workerTick, startUtc, DISCLAIMER };
