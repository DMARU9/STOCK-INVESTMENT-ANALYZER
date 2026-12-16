"""アプリケーション設定読み込みユーティリティ.

Pydantic Settings v2 を用いて環境変数や .env から設定を読み込みます。
このモジュールはアプリケーション全体で共有する設定スキーマを定義します.
"""

from __future__ import annotations

from typing import Optional

from pydantic import Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.exceptions.system import SettingsValidationError


class BatchProcessingSettings(BaseSettings):
    """バッチ処理関連の設定.

    Attributes:
        batch_size (int): バッチあたりの処理対象数.
        max_concurrent (int): 同時実行タスク数の上限.
        retry_attempts (int): リトライ試行回数.
        retry_delay (float): リトライ間の遅延（秒）.
        request_timeout (int): HTTP リクエストタイムアウト（秒）.
        operation_timeout (int): 全体操作のタイムアウト（秒）.
        rate_limit_calls (int): 指定期間内の API 呼び出し上限.
        rate_limit_period (int): レート制限の時間窓（秒）.
        max_consecutive_failures (int): EDINETバッチの連続失敗による早期中止閾値.
    """

    # バッチサイズ
    batch_size: int = Field(default=100, ge=1, le=1000, description="Number of symbols per batch")

    # 並列実行数（同時処理銘柄数）
    max_concurrent: int = Field(default=20, ge=1, le=100, description="Maximum concurrent tasks")

    # リトライ設定
    retry_attempts: int = Field(
        default=3,
        ge=0,
        le=10,
        description="Number of retry attempts on failure",
    )

    retry_delay: float = Field(
        default=1.0,
        ge=0.1,
        le=60.0,
        description="Delay between retries in seconds",
    )

    # タイムアウト設定
    request_timeout: int = Field(
        default=30, ge=5, le=300, description="HTTP request timeout in seconds"
    )

    operation_timeout: int = Field(
        default=3600,
        ge=60,
        le=86400,
        description="Overall operation timeout in seconds",
    )

    # レート制限設定
    rate_limit_calls: int = Field(
        default=2000, ge=1, le=10000, description="API calls per time window"
    )

    rate_limit_period: int = Field(
        default=3600,
        ge=60,
        le=86400,
        description="Rate limit time window in seconds",
    )

    # EDINETバッチ早期中止: 連続失敗がこの件数に達したら残ドキュメントを処理せず中止する
    max_consecutive_failures: int = Field(
        default=5,
        ge=1,
        le=1000,
        description="Abort EDINET batch after this many consecutive document failures",
    )

    # EDINET取得の並列数: ダウンロード・解析を同時に行う件数（既定1=逐次で安全側、
    # 全期間再取得時は再取得ランナーで10等を指定）。書き込みは並列数によらず直列化される。
    edinet_max_workers: int = Field(
        default=1,
        ge=1,
        le=50,
        description="Max concurrent EDINET download/parse workers (default 1 = sequential)",
    )

    model_config = SettingsConfigDict(
        env_prefix="BATCH_",
        env_file=".env",
        extra="ignore",
    )


class Settings(BaseSettings):
    """アプリケーション設定（環境変数から読み込み）.

    Pydantic Settings v2 を利用して設定を読み込みます。必要に応じて
    ``.env`` ファイルも参照します。

    Attributes:
        APP_NAME (str): アプリケーション名.
        APP_VERSION (str): アプリケーションのバージョン.
        DEBUG (bool): デバッグフラグ.
        ENV (str): 実行環境識別子（development/production/test）.
        batch (BatchProcessingSettings): バッチ処理関連のネスト設定.
    """

    # アプリケーション基本設定
    APP_NAME: str = Field(..., description="Application name")
    APP_VERSION: str = Field(..., description="Application version")
    DEBUG: bool = Field(False, description="Debug flag")

    # SQLAlchemy の echo（全SQLログ出力）の明示設定。
    # None（未設定）なら DEBUG かつ非本番環境でのみ echo する既定に寄せる。
    DB_ECHO_SQL: Optional[bool] = Field(
        default=None,
        description="Echo SQL. None=derive from DEBUG/ENV (off in production).",
    )
    ENV: str = Field(
        "development",
        description="Environment identifier: development/production/test",
    )

    # データベース設定
    # `DATABASE_URL` を必須の接続設定として扱います（SQLite も URL 指定で指定してください）。
    DATABASE_URL: Optional[str] = Field(
        None,
        description="Full database URL (e.g. sqlite:///path/to/db or postgresql+asyncpg://...)",
    )

    # Engine tuning (kept for runtime configuration regardless of DB engine)
    DB_POOL_SIZE: int = Field(
        5,
        description="SQLAlchemy engine pool size (default: 5)",
    )
    DB_MAX_OVERFLOW: int = Field(
        10,
        description="SQLAlchemy engine max overflow (default: 10)",
    )

    # ロギング設定
    LOG_LEVEL: str = Field("INFO", description="Log level")
    LOG_FILE: str = Field("app.log", description="Log file name/path")
    LOG_DIR: str = Field("logs", description="Log directory path")
    LOG_FORMAT: str = Field(
        "text",
        description="Log format: text or json",
    )
    LOG_MAX_BYTES: int = Field(
        10 * 1024 * 1024,
        description="Max log file size in bytes (default: 10MB)",
    )
    LOG_BACKUP_COUNT: int = Field(
        5,
        description="Number of backup log files to keep",
    )
    # Repository / API limits
    # 最大取得件数の上限値（例: get_recent やページネーションで使用）
    MAX_RECENT_LIMIT: int = Field(
        1000,
        description=("Maximum number of records returned by get_recent-style " "queries"),
    )

    # Yahoo Finance API設定
    YAHOO_FINANCE_TIMEOUT: int = Field(
        30,
        description="Yahoo Finance API timeout in seconds (default: 30)",
    )
    YAHOO_FINANCE_MAX_RETRIES: int = Field(
        3,
        description="Max retries for Yahoo Finance API calls (default: 3)",
    )
    YAHOO_FINANCE_RETRY_BACKOFF: float = Field(
        1.0,
        description="Backoff factor for retries (default: 1.0)",
    )
    YAHOO_FINANCE_CONCURRENCY_LIMIT: int = Field(
        10,
        description="Max concurrent requests (default: 10)",
    )

    # CORS設定: 開発時は localhost をデフォルトで許可する
    CORS_ALLOW_ORIGINS: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        description=(
            "Allowed origins for CORS. In environment variables, " "provide a comma-separated list"
        ),
    )

    CORS_ALLOW_CREDENTIALS: bool = Field(
        True, description="Whether to allow credentials in CORS responses"
    )

    CORS_ALLOW_METHODS: list[str] = Field(
        default_factory=lambda: ["*"],
        description="Allowed HTTP methods for CORS",
    )

    CORS_ALLOW_HEADERS: list[str] = Field(
        default_factory=lambda: ["*"],
        description="Allowed HTTP headers for CORS",
    )

    # EDINET API 設定
    # - サービスによっては Subscription-Key が必要になるため環境変数で管理します
    EDINET_SUBSCRIPTION_KEY: Optional[str] = Field(
        None, description="Subscription key for EDINET API (if required)"
    )
    EDINET_API_BASE_URL: Optional[str] = Field(
        None, description="Base URL for EDINET API (defaults to the current host)"
    )

    # TDnet 開示イベント設定（やのしん TDnet WEB-API）
    # - 生 JSON 保存先（取得不能時の再投入用。やのしん停止リスク対策）
    TDNET_RAW_JSON_DIR: Optional[str] = Field(
        None, description="Directory to save raw TDnet JSON responses"
    )
    # API コール間隔の最小値（秒）。設計どおり最低 0.5 秒。
    TDNET_MIN_INTERVAL_SECONDS: float = Field(
        0.5, description="Minimum interval between TDnet API calls in seconds"
    )
    # 1実行あたりの API コール数上限（日次上限）
    TDNET_DAILY_API_LIMIT: int = Field(5000, description="Max TDnet API calls per run")

    # 決算短信サマリー XBRL 設定（JPX 恒久アーカイブ）
    # - 生 XBRL ZIP 保存先（容量が許す範囲。未設定の場合は保存しない）
    EARNINGS_XBRL_RAW_DIR: Optional[str] = Field(
        None, description="Directory to save raw earnings XBRL ZIP archives"
    )
    # JPX アーカイブ取得間隔の最小値（秒）。設計どおり最低 0.5 秒。
    EARNINGS_MIN_INTERVAL_SECONDS: float = Field(
        0.5, description="Minimum interval between JPX archive fetches in seconds"
    )

    # 業績予想修正 XBRL 設定（TDnet url_xbrl 直接取得。JPXアーカイブには存在しない）
    # 取得間隔の最小値（秒）。設計どおり最低 0.5 秒。
    FORECAST_REVISION_MIN_INTERVAL_SECONDS: float = Field(
        0.5, description="Minimum interval between forecast revision XBRL fetches in seconds"
    )

    # 自己株式開示 PDF 設定（XBRLなし。document_url の PDF を取得します）
    BUYBACK_MIN_INTERVAL_SECONDS: float = Field(
        0.5, description="Minimum interval between buyback PDF fetches in seconds"
    )

    # 銘柄別信用取引残高（JPX PDF）設定
    # 生 PDF の保存先
    MARGIN_BALANCE_RAW_DIR: str = Field(
        default="data/margin_balance_raw",
        description="Directory to store raw JPX margin balance PDFs",
    )
    # JPX への取得間隔の最小値（秒）。負荷を抑えるため最低 1 秒。
    MARGIN_MIN_INTERVAL_SECONDS: float = Field(
        1.0, description="Minimum interval between JPX margin balance fetches in seconds"
    )
    # 公表済みの日付を何営業日分まで再確認するか（遅延公表・差し替え対策）
    MARGIN_PENDING_DAYS: int = Field(
        5, description="Number of business days to re-check published margin balance PDFs"
    )

    # バッチ処理設定
    batch: BatchProcessingSettings = Field(default_factory=BatchProcessingSettings)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # 未定義の環境変数は無視する
    )

    @model_validator(mode="after")
    def _validate_database_configuration(self) -> "Settings":
        """`DATABASE_URL` が指定されていなければ、個別の DB_* 設定が揃っていることを確認する.

        CI 環境では `.env` が存在しないことがあるため、`DATABASE_URL` が与えられれば
        個別設定を省略できるようにする。
        """
        # Require a full DATABASE_URL to be defined.
        if not self.DATABASE_URL:
            raise ValueError("Database configuration incomplete. Provide DATABASE_URL.")

        return self

    @property
    def is_production(self) -> bool:
        """実行環境が Production かどうかを返す."""
        return str(self.ENV).lower() == "production"

    @property
    def is_development(self) -> bool:
        """実行環境が Development かどうかを返す."""
        return str(self.ENV).lower() == "development"

    @property
    def is_test(self) -> bool:
        """実行環境が Test かどうかを返す."""
        return str(self.ENV).lower() == "test"


def get_settings() -> Settings:
    """設定インスタンスを返す（カスタム例外でラップ）.

    Returns:
        Settings: アプリケーション設定インスタンス

    Raises:
        SettingsValidationError: 設定値のバリデーションに失敗した場合
    """
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        # Pydantic ValidationErrorをカスタム例外でラップ
        # エラー詳細を抽出
        error_details = {
            "errors": [
                {
                    "field": ".".join(str(loc) for loc in error["loc"]),
                    "message": error["msg"],
                    "type": error["type"],
                }
                for error in exc.errors()
            ]
        }

        raise SettingsValidationError(
            message=(
                "Failed to load application settings. "
                "Please check your .env file and environment variables."
            ),
            context={"details": error_details, "original_error": exc},
        ) from exc
