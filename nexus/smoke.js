'use strict';
// 本物の学習結果で予想エンジンが動くかの確認（GitHub Actions 用）。買い目や確率は出さず、件数だけ出す（公開リポジトリのため）。
const path = require('path');
const { createEngine } = require('./engine');
const { dirSource } = require('./server');
(async () => {
  const [dataDir, day] = process.argv.slice(2);
  const source = dirSource(dataDir);
  const t0 = Date.now();
  const e = await createEngine({ source, appPass: process.env.APP_PASS });
  console.log('ready', e.ready, 'version', e.modelVersion, '起動', Date.now() - t0, 'ms');
  if (!e.ready) process.exit(1);
  const d = await source.get(day + '.json');
  const t1 = Date.now();
  const out = await e.predictDay(day, d.races, r => !r.cancel && !!r.deadline);
  const cnt = {}; let bad = 0;
  for (const x of out) for (const k of x.kinds) { cnt[k.kind] = (cnt[k.kind] || 0) + 1; if (!Array.isArray(k.keys) || !k.keys.length || !(k.p >= 0 && k.p <= 1)) bad++; }
  console.log('レース', d.races.length, '予想', out.length, '種類ごと', JSON.stringify(cnt), '形のおかしいもの', bad, '計算', Date.now() - t1, 'ms');
  const t2 = Date.now(); await e.predictDay(day, d.races, r => r.id === d.races[0].id); console.log('1レースだけ', Date.now() - t2, 'ms');
  if (bad || !out.length) process.exit(1);
})();
