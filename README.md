# ashi ブランチ：足スコア検証（一般戦・23場）

BOATCASTのオリジナル展示（一周・まわり足・直線）と展示タイムを、枠ごとの補正後に6艇の相対値（z）にして重みづけした「足スコア」が、どれだけ足の良し悪しを見分けられているかを日々検証する。

- `data/heiwajima.txt` `data/hamanako.txt` `data/biwako.txt` `data/omura.txt` `data/shimonoseki.txt` `data/tamagawa.txt` `data/toda.txt` `data/gamagori.txt` `data/marugame.txt` `data/kiryu.txt` `data/kojima.txt` `data/mikuni.txt` `data/naruto.txt` `data/fukuoka.txt` `data/ashiya.txt`：1レース1行のデータ（9月〜はBOATCAST画面から収集、以降は data ブランチの history/ と oriten/ から自動追記）
- `data/grades.json`：日付ごとのグレード（SG・G1・G2は分析から除外）
- `config.json`：採用式と比較する式、場ごとの対象期間（since＝新モーター導入後）
- `daily.py DATA_DIR`：追記＋分析、`reports/YYYYMMDD.md` を作成（採用式の検証＋場専用補正の検証）
- 補正値（枠別）：`lib/gama.py` の CORR

## レポートの暗号化（2026/12/18 殿の指示）

- レポートは平文で commit しない。`reports/*.md` は .gitignore 済み。`python3 seal_reports.py` でアプリの合言葉の公開鍵（pub.txt）で封をし、`reports_enc/YYYYMMDD.json` だけを commit する。
- 開けるのは合言葉を持つ側だけ（main の scraper/crypt.py の unseal）。日次の作業では開けられないので、前回との比較は、データを追記する前に `python3 prev.py` で出し直した数字を使う。
