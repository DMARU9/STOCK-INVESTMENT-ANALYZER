# Oracle 反映手順（PR3 以降のデータベース更新）

Oracle 上の運用 DB へ、PR1〜PR3 の変更（マイグレーションと遡及取得）を反映する手順です。
各手順に実行前確認と失敗時の戻し方を書いてあります。**「確認ポイント」で止まる** のを守ってください。

## 前提（2026-12-11 時点の実測）

| 項目 | 値 |
| --- | --- |
| Oracle 上の DB | `~/SQLite/stockdb.db`（約 9.5GB） |
| 最終更新日 | 2026-04-18（日足に約8か月の欠落） |
| バックアップ | `~/SQLite/stockdb.db.bak-20261211`（取得済み） |
| Oracle 側 clone | develop をチェックアウト。作業ツリーに変更1件あり（内容未確認） |
| cron ログ | 約 240MB に肥大 |

> パスは前回の実測時点のものです。手順実行時に実際のパスを確認してください
> （`ls ~/SQLite/`、`crontab -l`）。

## 0. 作業前の確認ポイント（破壊的操作の前に必ず止まる）

ここから先は DB を変更します。次をすべて満たすことを確認してから進んでください。

- [ ] 新バックアップが取れている（下記 1 の手順で日時付きで新規取得する）
- [ ] `stockdb.db` を書き込んでいるプロセス（cron のバッチ）が走っていない
- [ ] Oracle 側 clone の作業ツリー変更の中身を確認し、取り込み方針を決めた
- [ ] 遡及取得の期間・時間軸を決めた

## 1. バックアップ確認

```bash
ls -lh ~/SQLite/stockdb.db ~/SQLite/stockdb.db.bak-*
```

既存の `stockdb.db.bak-20261211` があっても、今回の作業の直前に **新しく** 取ります
（作業前の状態を保証するため）。

```bash
sqlite3 ~/SQLite/stockdb.db ".backup '$HOME/SQLite/stockdb.db.bak-$(date +%Y%m%d-%H%M)'"
ls -lh ~/SQLite/stockdb.db.bak-$(date +%Y%m%d)-*
```

- `.backup` はオンラインコピー（DB をロックせず一貫したコピー）を取ります。`cp` は使わない。
- 容量が心配なら WAL をチェックポイントしてから実行:
  `sqlite3 ~/SQLite/stockdb.db "PRAGMA wal_checkpoint(TRUNCATE);"`

**失敗時の戻し方（以降のどの手順でも同じ）:**

```bash
# バッチと cron を止めてから（手順 5 の逆）
cp ~/SQLite/stockdb.db.bak-YYYYMMDD-HHMM ~/SQLite/stockdb.db
rm -f ~/SQLite/stockdb.db-wal ~/SQLite/stockdb.db-shm
```

## 2. Oracle 側 clone の更新

作業ツリーに変更が残っているため、**上書き前に中身を確認**します。

```bash
cd ~/STOCK-INVESTMENT-ANALYZER   # Oracle 上の clone パス（要確認）
git status
git diff
```

- 変更が「残しておくべきもの」なら `git stash push -m "before-pr3-$(date +%Y%m%d)"` で退避するか、
  コミットしてから進む。**破棄（`git checkout -- .`）はユーザーの判断があるまでしない。**
- 変更が一時的な生成物（ログ・DB など）なら、`.gitignore` 対象か確認してから退避。

```bash
git fetch origin
git checkout develop
git pull --ff-only origin develop
git log --oneline -5        # 期待する最新コミットを確認
git status                 # クリーンであること
```

## 3. マイグレーション適用

適用されるマイグレーション（PR1〜PR3 分）を **先に確認** します。

```bash
source .venv/bin/activate    # または poetry install 済みの環境
alembic current             # 現在のリビジョン
alembic heads               # 最新リビジョン
alembic history             # current から head まで何が変わったかの確認
alembic upgrade head --sql  # 実行される SQL のドライラン（確認用）
```

確認ポイント: `--sql` の出力に `DROP TABLE`（stocks_1m/5m/15m/30m/1wk/1mo）が含まれることを
理解してから実行してください。downgrade は空テーブルの再作成のみで **データは戻りません**
（データはバックアップからの復元でしか戻せない）。

```bash
alembic upgrade head
alembic current            # head になっていること
```

**失敗時:** エラーが途中で出た場合は `alembic current` で位置を確認し、ログを残す。
DB が中途半端な状態なら手順 1 のバックアップから復元してやり直す。

## 4. DROP 後の VACUUM・ANALYZE

DROP したテーブルの領域を回収し、統計を更新します。VACUUM は DB 全体を書き直すため
**空きディスクが DB サイズ分以上必要** です。

```bash
df -h ~/SQLite                  # 空き容量が stockdb.db サイズより大きいこと
sqlite3 ~/SQLite/stockdb.db "PRAGMA analysis_limit=1000; PRAGMA optimize;"
sqlite3 ~/SQLite/stockdb.db "ANALYZE;"
sqlite3 ~/SQLite/stockdb.db "VACUUM;"
ls -lh ~/SQLite/stockdb.db      # サイズが減ったことを確認
```

- 時間がかかります（数 GB 規模なら十数分〜）。途中で中断しないこと。
- `VACUUM` はテンポラリ領域も使います（`PRAGMA temp_store_directory` の既定はシステムの /tmp）。
  /tmp が小さい環境では `TMPDIR=~/SQLite sqlite3 ...` のように作業ディレクトリを指定する。
- **失敗時:** VACUUM はトランザクション的に安全（失敗しても元 DB は壊れない）。空き容量を
  確保して再実行。DB が壊れたと疑われる場合だけバックアップから復元する。

## 5. 遡及取得の実行

cron のバッチと二重に走らないよう、まず cron を止めます。

```bash
crontab -l                  # 現在の cron を控える（実行中のバッチがあれば終わるのを待つ）
crontab -l > ~/crontab.bak
crontab -e                  # 株価バッチの行をコメントアウト、または一時的に全部止める
```

日足（1d）: 欠落期間（2026-04-19 以降）を埋める。

```bash
python -m scripts.batch.batch_fetch_stock_prices --timeframe 1d \
    --start 2026-04-19 --end 2026-12-10 --batch-size 50
```

時間足（1h）: Yahoo の制約で直近730日分しか取れない（後述「yfinance の制約」）。
まっ先に 730 日分を取り、必要なら日を分けて古い方から埋める。

```bash
python -m scripts.batch.batch_fetch_stock_prices --timeframe 1h \
    --start 2024-12-13 --batch-size 50
```

- 保存は既存の UPSERT 経由なので **冪等**。途中で失敗しても、同じコマンドを再実行すれば続きが埋まる
  （取得済みの範囲は上書き更新される）。
- 失敗した銘柄はログの `Failed` / `Errors` に残る。`Failed` が 0 になるまで再実行する。
- 実行ログを残す:

```bash
mkdir -p ~/logs
python -m scripts.batch.batch_fetch_stock_prices --timeframe 1d \
    --start 2026-04-19 --end 2026-12-10 2>&1 | tee ~/logs/backfill-1d-$(date +%Y%m%d-%H%M).log
```

**確認:**

```bash
sqlite3 ~/SQLite/stockdb.db \
  "SELECT MIN(timestamp), MAX(timestamp), COUNT(*) FROM stocks_1d;"
sqlite3 ~/SQLite/stockdb.db \
  "SELECT MIN(timestamp), MAX(timestamp), COUNT(*) FROM stocks_1h;"
```

**失敗時:** 冪等なので再実行。DB が壊れたと疑われる場合だけバックアップから復元（手順 1 参照）。

## 6. cron 再開確認

```bash
crontab ~/crontab.bak       # 止める前の内容に戻す（または crontab -e で解除）
crontab -l                 # 内容を確認
```

次回の実行を待ち、ログにバッチの成功が出ることを確認します（PATH 修正済み・JPX 404 は PR1 で修正済み）。

## 7. cron ログのローテーション（50MB）

cron の追記リダイレクト（`>> logs/cron_batch.log 2>&1`）で開かれたログは、実行中に
ファイルを差し替えても効きません（cron が開いた fd は元の inode を指し続ける）。
そのため **バッチ実行前に起動ラッパーがサイズを確認して退避する** 方式にします
（`scripts/batch/rotate_log.py`）。

- 閾値: **50MB**（`DEFAULT_MAX_BYTES`）
- 方式: 50MB を超えていたら `cron_batch.log.YYYYMMDD-HHMMSS` にリネームして gzip 圧縮。
  cron は次の実行から新しい `cron_batch.log` に追記する
- 世代管理: gzip 済みは **最新 7 個** まで保持し、古い世代は削除（`DEFAULT_KEEP`、約 7 週間分）

### crontab の書き方

ローテーションを先に実行してから、バッチ本体を同じ行で起動します。

```bash
# 1 行で: ローテート（50MB 超なら退避）→ ランナー実行 → 追記リダイレクト
30 3 * * * cd ~/STOCK-INVESTMENT-ANALYZER && mkdir -p logs && .venv/bin/python -m scripts.batch.rotate_log --log-file logs/cron_batch.log >> logs/rotate.log 2>&1; .venv/bin/python -m scripts.batch.runner >> logs/cron_batch.log 2>&1
```

- `rotate_log` は失敗してもバッチ本体を止めない（`;` で繋ぐ）。
- `rotate.log` はローテーション自体の記録用（小さい）。不要なら `/dev/null` へ。
- 手動で試す場合:
  ```bash
  .venv/bin/python -m scripts.batch.rotate_log --log-file logs/cron_batch.log --max-bytes 1048576 --keep 3
  ls -lh logs/   # cron_batch.log.YYYYMMDD-HHMMSS.gz ができ、cron_batch.log は消える（次回の >> で再作成）
  ```

### 既存の肥大ログ（約 240MB）の初回処理

導入時に一度だけ手動で処理します。**いきなり削除しない** でください（障害調査に使う可能性）。

```bash
ls -lh ~/logs/*.log ~/logs/cron* 2>/dev/null
tail -n 100 ~/logs/cron_batch.log   # 直近の実行結果を確認
gzip ~/logs/cron_batch.log          # cron_batch.log.gz が残る（次回実行で新規ファイルに追記）
```

## yfinance の制約（実測 2026-12-11）

`yfinance` 1.8.0 / Yahoo Finance で確認した事実です。

| interval | 制約 | 挙動 |
| --- | --- | --- |
| `1h` | 要求レンジ全体が **直近730日以内** であること | 開始日が730日より古いと **空の DataFrame**（エラーではなく空）。`period="730d"` は約5062行まで取得可（7203.T で実測） |
| `1d` | 実質なし | `period="max"` で 1999 年まで取得可（7203.T で実測 6893行） |

遡及取得のコードは、1h で開始日が730日より古い場合、開始日を自動で730日に丸めて警告ログを出します
（`YFINANCE_1H_MAX_LOOKBACK_DAYS`）。API のバックフィル結果には `start_clamped: true` が入ります。
丸めが起きた場合、それより古い時間足は Yahoo からは取得できません（別データ源が必要）。

## 実行前後のチェックリスト

- [ ] 新バックアップを取得した（`sqlite3 .backup`）
- [ ] `git status` / `git diff` で作業ツリー変更を確認した
- [ ] `alembic upgrade head --sql` の内容を確認した
- [ ] 空き容量が DB サイズ分以上ある
- [ ] cron を止め、実行中のバッチが終わるのを待った
- [ ] 遡及取得のログを保存した
- [ ] `Failed` が 0 になるまで再実行した
- [ ] stocks_1d / stocks_1h の MIN/MAX タイムスタンプを確認した
- [ ] cron を戻し、次回実行の成功をログで確認した
- [ ] cron ログを圧縮した
