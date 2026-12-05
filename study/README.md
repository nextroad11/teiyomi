# 集計用（本番とは関係なし）

使い方（Claude の作業環境で）：
1. 鍵を作る：`python3 -c "from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey as K;from cryptography.hazmat.primitives import serialization as s;k=K.generate();open('study_priv.hex','w').write(k.private_bytes(s.Encoding.Raw,s.PrivateFormat.Raw,s.NoEncryption()).hex());open('study/pub.txt','w').write(k.public_key().public_bytes(s.Encoding.Raw,s.PublicFormat.Raw).hex())"`（study_priv.hex はリポジトリに入れない）
2. study/dates.txt に日付（空白区切り）を書く
3. study-psum ブランチに commit・push → Actions の study が動く
4. `gh run view <id> --log > log.txt` → `python3 study/unseal.py rows.json`（study_priv.hex と log.txt を同じ場所に置いて実行）→ log.txt は消す
出力（rows.json）：全レース1行ずつ。id, ana（穴レース）, toku（特別戦）, cls1（1号艇の級）, p12/m12（イン飛び上位12点のAI確率の合計・合成オッズ）, p18/m18, hit12/hit18, res, pay, share, gap, lose（AIの1号艇が負ける確率）, m1（世間の1号艇1着の見込み）, preAt, mins
