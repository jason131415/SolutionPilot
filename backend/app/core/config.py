from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Sprint 31: resolve .env from this file's location, NOT from the process CWD.
# `env_file=".env"` used to be CWD-relative, and this app is launched from two
# different CWDs — the repo root (docker-compose, `alembic upgrade head` inside
# the container) and `backend/` (pytest, alembic locally). There is no .env in
# backend/, so `cd backend && pytest` silently loaded no dotenv at all and 44
# cases died with "SECRET_KEY is not configured" unless every variable was
# re-exported by hand. The CI workflow only stayed green because it injects
# them explicitly.
#
# Priority: the repo-root .env is the canonical, complete file (root
# .env.example documents every variable) and wins over the legacy 3-variable
# backend/.env when both exist. Environment variables still take precedence
# over any dotenv value — that is what makes the container work, since
# docker-compose injects real env vars and ships no .env into the image.
#
# Wrapped in is_file() so a missing file is simply absent rather than an
# "empty" entry; Settings() must still construct in a bare environment.
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_REPO_ROOT = _BACKEND_ROOT.parent

_ENV_FILES = tuple(
    str(p) for p in (_BACKEND_ROOT / ".env", _REPO_ROOT / ".env") if p.is_file()
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SolutionPilot API"
    app_version: str = "0.1.0"
    api_v1_prefix: str = "/api/v1"
    # RC1 P0-04: runtime environment. "production" enables startup validation
    # (fail fast on missing SECRET_KEY / LLM_API_KEY, warn on missing
    # SMTP_HOST) and production password-reset behavior (SMTP only, file sink
    # disabled). Anything else is treated as development.
    app_env: str = "development"

    # PostgreSQL connection. Override via DATABASE_URL in .env / environment.
    database_url: str = (
        "postgresql+psycopg://solutionpilot:solutionpilot@localhost:5432/solutionpilot"
    )
    # Sprint 50 (P1-15 连带修复): host connections must not hang forever on a
    # blackholed address. On Windows `localhost` resolves to ::1 first, and
    # since the DB publishes IPv4-only (127.0.0.1) the ::1 attempt is silently
    # dropped — a connect with no timeout waits indefinitely. connect_timeout
    # makes psycopg fail that attempt and fall through to 127.0.0.1.
    db_connect_timeout_seconds: int = 10

    # LLM (OpenAI-compatible; defaults to DeepSeek). Empty key => agents fall back to rule engines.
    llm_api_base: str = "https://api.deepseek.com"
    llm_api_key: str = ""
    deepseek_api_key: str = ""
    llm_model: str = "deepseek-chat"
    llm_timeout: float = 120.0
    # RC2: LLM provider selection. "" (default) => real OpenAI-compatible
    # client. "fake" => deterministic FakeLLMClient for tests/CI ONLY. Hard-
    # gated to APP_ENV=test (get_llm_client raises RuntimeError elsewhere and
    # validate_production_settings fails fast in production); accepts no real
    # key and makes no network calls. See app/ai/fake_llm.py.
    llm_provider: str = ""
    # Opt-in retest only. Ledger must be explicitly initialized offline and
    # shared by every worker/probe in this authorization, outside business DB.
    llm_retest_mode: bool = False
    # Separate opt-in contract; S2's original20/4096 limits remain the default.
    llm_retest_profile: str = "s2"
    llm_retest_authorization: str = ""
    llm_retest_ledger: str = ""
    llm_retest_request_limit: int = 20
    # Explicit opt-in for the isolated retest; ordinary provider behavior stays unchanged.
    llm_retest_thinking: str = ""
    # Sprint 34: ceiling on the prompt half of a request, in estimated tokens
    # (see agents/base_agent.estimate_tokens). The completion is budgeted
    # separately by each agent's `max_tokens`. Typical inputs here are ~5 KB, so
    # this only bites on unusually large projects — which is the point.
    # Sprint 61 (2026-09-16): 24000 used to silently truncate the tail of a
    # large project's document context (交付计划/WBS sit at the end of
    # _build_doc_context), so implementation_plan regenerated with invented
    # milestone/WBS ids. Bumped for large enterprise project contexts (~24k+ tokens).
    # tokens, well inside the model window, and 40000 keeps ~60% headroom for
    # growth before _fit_prompt (which now also front-loads the critical
    # sections) has to cut anything.
    llm_max_prompt_tokens: int = 64000
    # Hard ceiling on LLM calls for one logical operation (covers retries,
    # length continuations, and schema repair without starving normal runs).
    llm_max_calls_per_operation: int = 5
    # Sprint 47: base delay (seconds) for the exponential backoff between
    # retries of retryable LLM failures (§5.6). Retry i waits base * 2**i, so
    # with the default the two retries wait 1s and 2s. Set to 0 to disable
    # waiting (not recommended against a throttling provider).
    llm_retry_backoff_seconds: float = 1.0
    # ---- Background jobs (Sprint 38; bounds added Sprint 48, P1-10) ----
    # Hard cap on jobs executing simultaneously. Each running job holds one
    # pool connection for its whole (LLM-driven) lifetime, so this must stay
    # well below the pool size (10+30) or web requests starve.
    job_max_concurrency: int = 4
    # Admission control at submit time: a project may hold at most this many
    # active (pending+running) jobs, and the whole process at most
    # job_max_pending_global — beyond that submit answers 429 instead of
    # queueing unboundedly.
    job_max_active_per_project: int = 4
    job_max_pending_global: int = 32

    # Sprint 34: price per 1M tokens, used only to *display* an estimated cost.
    # Both default to 0 = "prices not configured", in which case the usage API
    # reports cost as unavailable rather than inventing a number (§5.7). Set
    # these to your provider's current rates to get a figure.
    llm_price_input_per_mtok: float = 0.0
    llm_price_output_per_mtok: float = 0.0
    # Currency label shown alongside the estimate.
    llm_price_currency: str = "CNY"

    # ---- B2-R4-CONSOLIDATED-IMPLEMENT-01 (IC-01 / IC-04) ----
    # Wire audit: record what was ACTUALLY handed to the provider transport for
    # every LLM call, in a dedicated audit table whose `wire_text` column is an
    # unbounded Text — deliberately NOT the AgentRun.input_context slice (see
    # `agent_run_input_audit_chars` below), which is a bounded convenience copy
    # and therefore cannot serve as intake proof.
    wire_audit_enabled: bool = True
    # Store the full serialized payload. When False only the sha256 + length
    # are stored: intake membership can no longer be re-verified offline, so
    # any FULL proof derived from it must be downgraded (see
    # app/services/solution_integrity_v2.py).
    wire_audit_store_text: bool = True
    # Bounded convenience copies on AgentRun (historical 10000 / 20000). These
    # are DISPLAY limits only — never used as evidence. Raised here without
    # touching the column type (Text, no DB limit); a value of 0 means "keep
    # the historical slice" so behaviour is unchanged when not configured.
    agent_run_input_audit_chars: int = 10000
    agent_run_output_audit_chars: int = 20000
    # Solution generation strategy (RC4-B2 / 方案 C). "auto" keeps the legacy
    # single-call path for every project; "grouped" routes large projects
    # through domain grouping + batched full-text processing + ledger.
    solution_generation_strategy: str = "auto"
    # Enable batched generation automatically when projects exceed
    # `solution_grouped_min_requirements` (small/medium projects stay fast single-call).
    solution_grouped_generation: bool = True
    # Review structured-reference recovery (enabled by default so one imperfect
    # finding never discards an entire valid LLM review).
    review_reference_recovery: bool = True
    # Minimum requirement count above which "auto" chooses the grouped path.
    solution_grouped_min_requirements: int = 120
    # Per-batch prompt budget (estimated tokens) for requirement full text.
    solution_batch_token_budget: int = 24000
    # Max requirements allowed in a single batch before it is split further.
    solution_batch_max_requirements: int = 60

    # ---- User system (Sprint 21) ----
    # JWT signing key. MUST be set in production; empty => auth service fails
    # closed (login/register refuse to start issuing tokens).
    secret_key: str = ""
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 14
    bcrypt_rounds: int = 12

    # Bootstrap superuser, created only when the users table is empty.
    initial_admin_email: str = ""
    initial_admin_password: str = ""

    # ---- Database connection pool (Sprint 33) ----
    # Sized so the pool can actually serve the request concurrency. FastAPI runs
    # sync endpoints on anyio's default threadpool of 40
    # (anyio/_backends/_asyncio.py:3162), while `create_engine` defaults to
    # pool_size=5 + max_overflow=10 = 15 connections. The 16th concurrent request
    # waited out pool_timeout and then raised QueuePool limit.
    # 10 + 30 = 40 matches the threadpool. Keep workers × (size + overflow) under
    # PostgreSQL's own max_connections (100 by default) if this is ever run with
    # more than one uvicorn worker.
    db_pool_size: int = 10
    db_max_overflow: int = 30
    # A request that has waited this long for a connection has already failed
    # from the caller's point of view; the old 30s default just delayed the error.
    db_pool_timeout_seconds: float = 10.0

    # ---- Request size limits (Sprint 32) ----
    # Largest upload accepted. Enforced twice: BodySizeLimitMiddleware aborts the
    # request before Starlette parses it, and services/inputs.py re-checks after
    # parsing (defence in depth — the parser spools file parts to disk with no
    # size cap of its own).
    max_upload_bytes: int = 50 * 1024 * 1024
    # Largest request body of any kind. Sits above the upload cap because the
    # multipart envelope (boundaries + part headers) adds to the wire size.
    max_request_body_bytes: int = 52 * 1024 * 1024

    # ---- Password-reset delivery (Sprint 32) ----
    # SMTP is the production channel. Empty smtp_host => fall back to the file
    # sink below. See services/reset_delivery.py.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    # Where the file sink writes when SMTP is not configured. Deliberately a
    # file rather than stdout, so a live reset token stays out of the log
    # pipeline. Relative paths resolve against the process CWD (the repo root
    # for local runs, /app in the container); `.tmp/` is gitignored.
    reset_token_sink_path: str = ".tmp/password_reset_tokens.log"

    # ---- IM notifications (Sprint 27 D1) ----
    # Feishu custom-bot webhook URL; empty => channel disabled (no-op).
    feishu_webhook_url: str = ""
    gate_notify_enabled: bool = True

    # ---- Observability (RC3) ----
    # JSON-structured log lines on stdout/stderr. Development default stays
    # human-readable; docker-compose.prod.yml sets LOG_JSON=true so the same
    # Docker-collected stream is machine-parseable in production.
    log_json: bool = False
    # Optional Sentry error aggregation (RC3-04). Empty DSN => disabled, no
    # network traffic. APP_ENV=test never initializes even with a DSN set.
    # Never hardcode a DSN here or in any committed file.
    sentry_dsn: str = ""
    # Falls back to APP_ENV; release falls back to app_version.
    sentry_environment: str = ""
    sentry_release: str = ""
    # Tracing is OFF by default; a Beta needs error aggregation, not
    # distributed tracing. Keep any non-zero value very conservative.
    sentry_traces_sample_rate: float = 0.0

    @model_validator(mode="after")
    def _resolve_api_key_alias(self) -> "Settings":
        # Allow users to supply either LLM_API_KEY (any OpenAI-compatible
        # provider) or DEEPSEEK_API_KEY (default provider convenience alias).
        if not self.llm_api_key and self.deepseek_api_key:
            self.llm_api_key = self.deepseek_api_key
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


def validate_production_settings(settings: Settings) -> list[str]:
    """Return production configuration problems (RC1 P0-04).

    Called at startup from app/main.py. Missing critical variables raise
    RuntimeError — a production server must fail at boot, not surface errors
    mid-use (SECRET_KEY would fail closed on first login, LLM_API_KEY would
    silently degrade every agent to the rule engine). Recoverable gaps are
    returned as a list so the caller can log a clear warning; the production
    compose overlay additionally fails fast on SMTP_HOST at compose time.
    """
    if settings.app_env != "production":
        return []

    if not settings.secret_key:
        raise RuntimeError(
            "Production configuration error: SECRET_KEY is not set. Generate one "
            'with `python -c "import secrets; print(secrets.token_hex(32))"` and '
            "set it in .env.production / the environment."
        )
    if not settings.llm_api_key:
        raise RuntimeError(
            "Production configuration error: LLM_API_KEY is not set. A public "
            "Beta requires a configured LLM provider (the rule-engine fallback "
            "is a development-time behavior). Set LLM_API_KEY in .env.production "
            "/ the environment."
        )

    problems: list[str] = []
    if settings.llm_provider == "fake":
        raise RuntimeError(
            "Production configuration error: LLM_PROVIDER=fake is not allowed. "
            "The deterministic FakeLLMClient is a test/CI-only provider, hard-"
            "gated to APP_ENV=test; it must never serve production traffic."
        )

    if not settings.smtp_host:
        problems.append(
            "SMTP_HOST is not configured in production — password-reset tokens "
            "cannot be delivered by email and the file sink is disabled in "
            "production. docker-compose.prod.yml refuses to start without "
            "SMTP_HOST; non-compose deployments must set it before going public."
        )
    return problems
