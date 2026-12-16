# scripts/batch

このディレクトリは日次／バッチ処理用のスクリプトを格納します。簡易説明と実行コマンド例を示します。

概要
- `runner.py` : デフォルトで登録されたバッチジョブを順次実行するランナー（`python -m scripts.batch.runner`）。ジョブ別のログを `log/` 配下に出力します（毎回上書き、先頭に実行時刻を出力）。
  既定では取得系ジョブ（銘柄マスタ、株価日足・時間足、日経225、EDINET 日次取得、JPX 銘柄別信用取引残高）のみを実行し、計算系ジョブ（スクリーニング、レラティブストレングス計算）は実行しません。計算系も実行する場合は `--enable-compute-jobs` を指定します（関連する設定・テーブル・データは残しているため、フラグでいつでも再開できます）。

主要スクリプト（簡易説明）
- `batch_fetch_stock_master.py` : `/api/v1/stock-master/fetch` を TestClient 経由で呼び出して銘柄マスタを更新します。`--sample` オプションあり。
- `batch_fetch_stock_prices.py` : 全銘柄の株価を一定期間分取得して保存するバッチ。`--days`/`--timeframe`/`--batch-size` オプションあり。
- `batch_fetch_edinet_data.py` : EDINET データを取得するバッチ（`--start-date`/`--end-date` が必須）。ランナーは既定で前日を指定して呼び出します。
- `batch_run_screening.py` : スクリーニング処理を実行するバッチ（ScreeningService を使用）。
- `batch_dividend_yield_monitoring.py` / `batch_dividend_yield_history.py` : 配当利回り関連の監視・履歴処理バッチ。
- `batch_fetch_margin_balance.py` : JPX の「銘柄別信用取引残高」（日次 PDF）を取得し、生 PDF を保存したうえで `margin_balance` / `margin_balance_document` に追記します。同一内容の再取得は冪等にスキップし、訂正・再公表は revision を上げた新行として残します。生 PDF は版別パスに保存し、解析に失敗した版も残します（旧版は上書きしません）。初回は `--force`（公表ページの全営業日）、通常は未蓄積の日付＋直近 `MARGIN_PENDING_DAYS` 営業日の再確認、`--status` で蓄積状況、`--date YYYY-MM-DD` で日付指定。明示指定日が公表ページに無い場合は異常終了します（終了コード 3）。403/429 が続くとバックオフ後に中止します（終了コード 2）。`pdftotext`（poppler-utils）が必要です。
- `batch_extract_margin_candidates.py` : 蓄積した信用残高から「信用買い残が5営業日で -20% 以上減・株価 +3% 未満・本業黒字・下方修正なし・分割除外」の候補を読み取り専用で抽出して表示します（売買指示はしません）。既存データで判定できない項目は `missing` に欠損理由を出します。
- `rotate_log.py` : cron バッチログのローテーション（50MB 超で gzip 退避、最新 7 世代保持）。cron 行の先頭で実行します（`python -m scripts.batch.rotate_log --log-file logs/cron_batch.log`）。cron の書き方は `docs/operations/oracle-reflect-runbook.md` の「cron ログのローテーション」を参照。

- `initial_only_update_stock_master_and_prices.py` : プロジェクトの初回セットアップ時にのみ実行することを意図したスクリプト。銘柄マスタを全取得して保存し、全銘柄の `1d` 株価を取得してDBに保存します（大規模処理のため通常運用では実行しないでください）。

ログ
- ジョブ実行ログは `log/` 配下に `scripts_batch_<module>.log` の形式で出力されます（ランナー経由で実行した場合）。

実行例（リポジトリルートで実行）
```powershell
poetry run python -m scripts.batch.runner
poetry run python -m scripts.batch.runner --dry-run
poetry run python -m scripts.batch.runner --stop-on-first-error
poetry run python -m scripts.batch.runner --enable-compute-jobs

# 単体ジョブを直接実行
poetry run python -m scripts.batch.batch_fetch_stock_master
poetry run python -m scripts.batch.batch_fetch_stock_master --sample --sample-size 100 --batch-size 500
poetry run python -m scripts.batch.batch_fetch_stock_prices --days 30
poetry run python -m scripts.batch.batch_fetch_edinet_data --start-date 2025-06-24 --end-date 2025-06-24
poetry run python -m scripts.batch.batch_fetch_margin_balance             # 日次（未蓄積＋直近5営業日を再確認）
poetry run python -m scripts.batch.batch_fetch_margin_balance --force     # 初回（公表ページの全営業日）
poetry run python -m scripts.batch.batch_fetch_margin_balance --status    # 蓄積状況
poetry run python -m scripts.batch.batch_extract_margin_candidates        # 候補抽出（読み取り専用）
# 初回セットアップ専用スクリプトの実行例（注意: 基本1回だけ実行）
poetry run python -m scripts.batch.initial_only_update_stock_master_and_prices --timeframe 1d --batch-size 500
```

スケジューラへの登録（例）
- Windows タスクスケジューラで PowerShell を実行する場合、アクションに次を指定します。
```powershell
cd "F:\TAKUMI\GitHub\STOCK-INVESTMENT-ANALYZER"
poetry run python -m scripts.batch.runner
```

- Oracle（Linux）の cron は **runner 経由の1本だけ**を登録します。信用残高取得は runner の取得系ジョブに含まれるため、`batch_fetch_margin_balance` を単体で cron に登録しないでください（runner と併用すると同じ PDF を二重に取得します）。**単体 cron の追加は禁止**です（runner 一本化。取得系・計算系とも runner から実行し、単体ジョブを cron に併設しません）。有効化は運用者が `crontab -e` で行います（リポジトリには crontab を置きません）。
- 既存の runner は **16:00（JST）に1本だけ**登録されています。下の例は既存の1本に合わせたもので、**これを既存 cron に追加登録しないでください**。runner が2本になると全ジョブが1日2回走ります（置き換える場合は既存行を編集し、行を増やさない）。
```cron
# 毎日 16:00（JST 想定のホスト時刻）。ログは追記。runner は1本だけ。
0 16 * * * cd $HOME/STOCK-INVESTMENT-ANALYZER && mkdir -p logs && .venv/bin/python -m scripts.batch.rotate_log --log-file logs/cron_batch.log >> logs/rotate.log 2>&1; .venv/bin/python -m scripts.batch.runner >> logs/cron_batch.log 2>&1
```
  `rotate_log` は失敗してもバッチ本体を止めないよう `;` で繋ぎます（ローテーションの記録は `logs/rotate.log` へ）。
  上は 16:00 の runner 1本を前提にした例です。既に 16:00 の runner がある場合はこの行を追加せず、既存設定をそのまま使ってください（追加すると runner が2本になり、全ジョブが1日2回走ります）。
  信用残高は JPX が翌営業日夕方に公表するため、runner 内の取得ジョブが毎回直近5営業日を再確認する追いつき方式です（内容が同じなら冪等にスキップ）。403/429 が続くとバックオフ後に中止します。取得間隔は経路によらず最低1秒です。

運用上の注意（短く）
- バッチは冪等性を意識してください（再実行で重複登録しないこと）。
- ランナーは既定で、1 つのジョブが失敗しても残りのジョブを実行し、最後に非ゼロ終了コードを返します（失敗ジョブはログに出ます）。最初の失敗で止めたい場合は `--stop-on-first-error` を指定してください。
- 必要ならログローテーションや監視（失敗時通知）を追加してください。
