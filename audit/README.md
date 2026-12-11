# 結論を言う前の監視（12/11 殿の指示）

殿の質問に答える前に、必ずこの順で通す。

1. 返事の文を下書きファイルに書く（例：/home/claude/audit_logs/draft.txt）。
2. 根拠.json を書く：
   - claims：主張ごとに text・class（VERIFIED/INFERRED/HYPOTHESIS/UNKNOWN/CONFLICT）・numbers（下書きに出す単位つきの数字）・a/b（2通りの計算の結果。VERIFIED は一致が必要）・quote（VERIFIED 以外は下書きの該当部分）
   - races：下書きに出すレースの ID（「三国5R」などの場名と照らし合わせる）
   - perf：成績から結論を言うとき n・select（選んだ期間）・test（確かめた期間）・chance（偶然でも起きる確率。50件未満は必須）・conclusion
   - changes：決まりの変更 what・changed_at・applies_from・approved_by（殿の言葉）・tono（当日に遡るときの殿の指示）
   - thresholds：線を引くとき what・basis（prereg・breakeven・tono・validated）
   - scope：known（分かっていること）・unknown（分からないこと）。下書きに「分かっていること」「分からないこと」の見出しと、その中身をそのまま載せる。分からないことが本当に無いときは unknown_none_reason（12/11 殿「どこまでわかっていて、どこからわからないかを明確に開示する」）
   - 結論の無い返事（了解など）は kind:"ack"（数字・主張を入れると FAIL）
3. `python3 /home/claude/teiyomi/audit/precheck.py 下書き 根拠.json` → PASS になるまで直す。
4. PASS した下書きの文を、そのまま返事にする。

送る前の門（stop_gate.py、Stop フック）が、最後の返事と PASS した下書きの一致を確かめ、合わなければ止める。新しい作業環境では `bash audit/install_hook.sh` を最初に実行する。
自動テスト：`python3 audit/test_precheck.py`（12/10〜11 に実際に起きた誤りを止められるか）。
記録（下書き・数字を含む）は /home/claude/audit_logs に置き、リポジトリには入れない。
機械で確かめられないこと（推論の正しさ・聞かれたことに答えているか・根拠.json が実際の計算と合っているか）は、この仕組みでは確かめられない。
