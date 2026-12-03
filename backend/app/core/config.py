from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Literal, Optional


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True)

    # Application
    APP_ENV: str = "development"
    APP_NAME: str = "VinUni HRA API"
    API_V1_PREFIX: str = "/v1"
    DEBUG: bool = False

    # Database - direct PostgreSQL connection string
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/hra"
    DATABASE_POOL_SIZE: int = 5

    # Supabase (optional - used for Auth and Storage if provided)
    SUPABASE_URL: Optional[str] = None
    SUPABASE_ANON_KEY: Optional[str] = None
    SUPABASE_SERVICE_ROLE_KEY: Optional[str] = None
    # Legacy HS256 verification only. Projects using asymmetric signing keys
    # (for example ES256) are verified through JWKS derived from SUPABASE_URL.
    SUPABASE_JWT_SECRET: str = ""
    SUPABASE_JWT_ISSUER: Optional[str] = None
    SUPABASE_JWKS_URL: Optional[str] = None
    SUPABASE_JWKS_CACHE_SECONDS: int = 300

    # Disabled by default. Set a unique random token only during first-admin
    # setup, over HTTPS and a restricted network; remove it afterwards.
    ADMIN_BOOTSTRAP_TOKEN: str = ""

    # Storage (local or Supabase)
    STORAGE_BACKEND: str = "local"  # "local" or "supabase"
    LOCAL_STORAGE_PATH: str = "./storage"
    SUPABASE_STORAGE_BUCKET_CV: str = "cv-originals"
    SUPABASE_STORAGE_BUCKET_EXTRACTED: str = "cv-extracted-text"

    # P3-3 public application portal. Off by default; when on, malware scanning
    # must be configured or submissions are refused (fail-closed).
    PUBLIC_INTAKE_ENABLED: bool = False
    PUBLIC_INTAKE_IP_SALT: str = ""
    PUBLIC_INTAKE_MAX_PER_IP_HOUR: int = 5
    PUBLIC_WITHDRAW_MAX_PER_IP_HOUR: int = 20
    # Number of reverse proxies that APPEND the client address to X-Forwarded-For
    # before the request reaches the API (nginx with $proxy_add_x_forwarded_for = 1).
    # The Next.js /v1 proxy forwards the header unchanged and does NOT count as a hop.
    # 0 means use the socket peer address, which behind the Next proxy is the proxy
    # itself, so every candidate would share one rate-limit bucket; outside
    # development/testing the validator below refuses 0 while the portal is enabled.
    # Never set this higher than the real number of appending proxies: the header is
    # client-controlled to the left of the trusted entries.
    PUBLIC_INTAKE_TRUSTED_PROXY_HOPS: int = 0
    # Version of the consent wording shown next to the tick boxes.
    PUBLIC_INTAKE_NOTICE_VERSION: str = "v4"  # one required consent for processing and Talent Pool reuse
    MALWARE_SCAN_MODE: Literal["off", "clamav"] = "off"
    CLAMD_HOST: str = "127.0.0.1"
    CLAMD_PORT: int = 3310
    CLAMD_TIMEOUT_SECONDS: float = 10.0
    # P3-1 Talent Pool: how long a CV may be reused, counted from when the application
    # was received (applications.created_at), not from when the consent was ticked.
    TALENT_POOL_RETENTION_MONTHS: int = 60
    # P3-1 phase 2: most pool applications one scan scores (rules only, no LLM).
    TALENT_POOL_SCAN_MAX: int = 300
    # F3.03: server-to-server API for a separate candidate website (/v1/intake, header X-Intake-Key).
    # Off by default; keys are created with scripts/intake_clients.py; without a valid key every call is 401.
    INTAKE_API_ENABLED: bool = False
    INTAKE_MAX_PER_CLIENT_HOUR: int = 1000

    # File upload limits
    MAX_FILE_SIZE_BYTES: int = 10_000_000  # 10 MB
    MAX_FILES_PER_BATCH: int = 50
    MAX_BATCH_SIZE_BYTES: int = 250_000_000  # 250 MB

    # F2.06 — image CVs (JPG/PNG) and images embedded in DOCX.
    # Tesseract language packs, joined with "+" (e.g. "eng+vie"). Every pack
    # listed here must be installed on the worker host.
    OCR_LANGUAGES: str = "eng"
    # Decompression-bomb guard: images above this pixel count are rejected.
    OCR_MAX_IMAGE_PIXELS: int = 16_000_000
    # A CV longer than this goes to the HR manual queue instead of being parsed
    # or OCR'd page by page (bounds CPU/memory for hostile uploads).
    MAX_DOCUMENT_PAGES: int = 20
    # Below this effective resolution the CV goes to the HR manual queue.
    OCR_MIN_DPI: int = 150
    # Variance of the Laplacian on the normalised grayscale image. Lower means
    # blurrier. Proposed default from a synthetic A4 test (readable at 35,
    # garbled at 10); recalibrate on a labelled image set before go-live.
    OCR_MIN_SHARPNESS: float = 20.0
    # Embedded DOCX images smaller than this (logos, icons) are not OCR-ed.
    OCR_DOCX_MIN_IMAGE_PIXELS: int = 40_000
    OCR_DOCX_MAX_IMAGES: int = 10

    # AI/LLM
    # local/openai/azure/compatible labels share the OpenAI-compatible transport.
    # "mock" = built-in synthetic AI for development until AI Core exposes its API.
    LLM_PROVIDER: str = "local"
    LLM_PROVIDER_NAME: Optional[str] = None
    LLM_MODEL_NAME: str = "vinuni/hra-llm-7b"
    LLM_API_BASE: Optional[str] = None
    LLM_API_KEY: Optional[str] = None
    # Server-only Fernet key used to encrypt API keys entered by an Admin for
    # an OpenAI-compatible provider. Generate one with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    # Rotating it makes previously stored provider keys undecryptable.
    AI_CONFIG_ENCRYPTION_KEY: str = ""
    # Optional JSON arrays. The environment default endpoint/model are always
    # included. These are operator policy, never editable in the UI.
    LLM_ALLOWED_API_BASES: list[str] = []
    LLM_ALLOWED_MODELS: list[str] = []
    LLM_TEMPERATURE_DEFAULT: float = 0.1
    # Optional provider seed. Leave unset unless the selected OpenAI-compatible
    # provider explicitly supports `seed`; determinism is still best-effort.
    LLM_SEED: int | None = None
    ALLOW_EXTERNAL_API: bool = False
    # Opt-in provider-enforced JSON Schema for matching. Some compatible
    # endpoints reject this response format, so it stays off by default and
    # client-side validation remains the fallback.
    LLM_STRICT_JSON_SCHEMA: bool = False

    # Matching/Scoring. Bump these versions whenever prompt, scoring or rule
    # behaviour changes; assessment fingerprints include them so old results
    # are never silently mixed with new behaviour.
    ASSESSMENT_POLICY_VERSION: str = "assessment-v2.0"
    MATCHING_POLICY_VERSION: str = "matching-v2.1"
    RANKING_POLICY_VERSION: str = "ranking-v2.0"
    CRITERIA_PROMPT_VERSION: str = "criteria-prompt-v2.1"
    PROFILE_PROMPT_VERSION: str = "profile-prompt-v2.0"
    MATCHING_PROMPT_VERSION: str = "matching-prompt-v2.0"
    # v1.5: years of experience come from work history only (education no longer counted).
    # v1.6: years/degree rules only MATCH when the criterion's field is evidenced.
    # v1.7: B.Eng./B.Sc./Kỹ sư recognised as bachelor-level degrees.
    # v1.8: dotted abbreviations (B.Eng., Ph.D.) no longer split evidence quotes.
    # v1.9: the same career length restated in the summary, work section and profile is counted once.
    # v1.10: "Bachelor's or Master's" asks for a bachelor level; IT-family degrees count for "Computer Science, ...".
    DETERMINISTIC_RULES_VERSION: str = "deterministic-rules-v1.10"
    MANDATORY_CRITERIA_WEIGHT_DEFAULT: float = 0.7
    NICE_TO_HAVE_WEIGHT_DEFAULT: float = 0.3
    MIN_EVIDENCE_COVERAGE: float = 0.7
    STRONG_MATCH_SCORE: int = 100
    MATCH_SCORE: int = 80
    NO_MATCH_SCORE: int = 0

    # Semantic retrieval (pgvector + BGE). Disabled by default: enabling it
    # changes the candidate chunks sent to the LLM fallback, so the full
    # semantic configuration is pinned into the assessment fingerprint.
    SEMANTIC_RETRIEVAL_ENABLED: bool = False
    EMBEDDING_PROVIDER: str = "disabled"  # disabled | bge_http | hash
    EMBEDDING_API_BASE: str | None = None
    EMBEDDING_API_KEY: str | None = None
    EMBEDDING_MODEL: str = "BAAI/bge-m3"
    EMBEDDING_DIMENSION: int = 1024
    EMBEDDING_INDEX_VERSION: str = "bge-index-v1"
    EMBEDDING_TIMEOUT_SECONDS: float = 30.0
    EMBEDDING_QUERY_INSTRUCTION: str = ""
    SEMANTIC_TOP_K: int = 5
    SEMANTIC_MIN_SIMILARITY: float = 0.35

    # Learning-to-Rank. OFF by default; SHADOW scores without changing the
    # published order, ACTIVE may reorder only inside the existing
    # mandatory-status/coverage gates when a gated model artifact is loaded.
    LTR_MODE: str = "OFF"  # OFF | SHADOW | ACTIVE
    LTR_MODEL_PATH: str | None = None
    LTR_MODEL_VERSION: str | None = None
    LTR_MIN_NDCG_AT_10: float = 0.70
    LTR_MIN_PAIRWISE_ACCURACY: float = 0.65
    LTR_MIN_HOLDOUT_EXAMPLES: int = 20
    LTR_MIN_HOLDOUT_GROUPS: int = 2

    # Langfuse AI observability. Disabled by default and metadata-first:
    # enabling it must never be required for LLM, worker or assessment
    # operations. Content capture is additionally blocked in production by
    # app.services.ai.langfuse_observability.
    LANGFUSE_ENABLED: bool = False
    LANGFUSE_PUBLIC_KEY: Optional[str] = None
    LANGFUSE_SECRET_KEY: Optional[str] = None
    LANGFUSE_HOST: Optional[str] = None
    LANGFUSE_BASE_URL: Optional[str] = None
    LANGFUSE_ENVIRONMENT: Optional[str] = None
    LANGFUSE_RELEASE: Optional[str] = None
    LANGFUSE_SAMPLE_RATE: float = 1.0
    LANGFUSE_CAPTURE_CONTENT: bool = False

    # Retention fallback only: the approved row in
    # app_private.retention_policy_versions decides (migration 00028: 12 months
    # after closing, or up to 5 years from an active Talent Pool consent).
    RETENTION_MONTHS: int = 60
    # F2.07 — reminder milestones before the due date (days) and the window in
    # which cases appear in the console before they are due.
    RETENTION_NOTICE_DAYS: list[int] = [30, 15, 7]
    # The periodic cycle (case sync, reopen guard, reminders) is off until
    # Legal & Privacy approves the process. It never deletes data by itself.
    RETENTION_SCHEDULER_ENABLED: bool = False
    RETENTION_SCHEDULER_INTERVAL_MINUTES: int = 60
    # Physical purge needs a one-time code sent to the confirming user.
    RETENTION_PURGE_REQUIRE_OTP: bool = True
    RETENTION_OTP_TTL_MINUTES: int = 10
    RETENTION_OTP_MAX_ATTEMPTS: int = 5
    # Development/testing only: return the OTP in the API response when no
    # email channel is configured. Refused in production by the validator.
    RETENTION_OTP_DEV_ECHO: bool = False
    # Frontend base URL used in reminder emails.
    APP_PUBLIC_URL: str = "http://localhost:3000"

    # Self-service accounts. Registration is off by default; accounts it creates
    # are INACTIVE with no role until an Admin approves them. Empty domain list = any domain.
    SELF_REGISTRATION_ENABLED: bool = False
    SELF_REGISTRATION_ALLOWED_DOMAINS: str = "vinuni.edu.vn"
    # Forgot-password link lifetime and per-account request cap per hour.
    PASSWORD_RESET_TTL_MINUTES: int = 30
    PASSWORD_RESET_MAX_PER_HOUR: int = 3
    # Old behaviour: anyone can get a reset link emailed at once, without an Admin. Off: people send a request
    # with a reason and an Admin approves it (api/reset_requests.py).
    PASSWORD_RESET_SELF_SERVICE: bool = False
    # Admin recovery page (/admin-recovery): whoever holds this key can set a new password for an Admin. At least
    # 32 random characters; empty = the page is off. Keep it like a system password (safe, password manager).
    ADMIN_RECOVERY_KEY: Optional[str] = None
    # Requests per address and hour for /auth/register and /auth/forgot-password (429 beyond it). 0 = off.
    AUTH_PUBLIC_MAX_PER_IP_HOUR: int = 10
    # Development/testing only: return the reset link in the API response when no
    # email channel is configured. Refused outside development/testing.
    PASSWORD_RESET_DEV_ECHO: bool = False

    # Candidate accounts on the public careers page (/apply). Off by default. Sign-in is "Continue with Google":
    # Google confirms the email address, so no verification mail is sent. Needs a Google OAuth client (web
    # application) whose redirect URI is CANDIDATE_GOOGLE_REDIRECT_URI. Separate from the Gmail mailbox client.
    CANDIDATE_ACCOUNTS_ENABLED: bool = False
    CANDIDATE_GOOGLE_CLIENT_ID: Optional[str] = None
    CANDIDATE_GOOGLE_CLIENT_SECRET: Optional[str] = None
    CANDIDATE_GOOGLE_REDIRECT_URI: str = (
        ""  # empty = APP_PUBLIC_URL + /v1/public/candidate/google/callback (through the web proxy)
    )
    CANDIDATE_SESSION_HOURS: int = 24 * 7

    # Outbound email (retention reminders and purge OTP). Disabled when empty.
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM: Optional[str] = None
    SMTP_STARTTLS: bool = True
    # F3.05 candidate emails. "record" (default) keeps the human-reviewed message in the
    # history without emailing anyone; "smtp" sends it through the SMTP settings above.
    CANDIDATE_EMAIL_SEND_MODE: Literal["record", "smtp"] = "record"
    # Shared recruiting mailbox used as From (e.g. tuyendung@vinuni.edu.vn); empty = SMTP_FROM,
    # then the HR user's own address. Replies always go to the HR user who sent it.
    CANDIDATE_EMAIL_FROM: Optional[str] = None
    CANDIDATE_EMAIL_MAX_PER_HOUR: int = 100
    # F3.03 email channel: a Gmail recruiting mailbox connected with Google sign-in.
    # Gmail announces new mail on a Pub/Sub topic; HRA pulls that subscription (no
    # public URL needed) and also re-syncs every GMAIL_FALLBACK_SYNC_MINUTES.
    GMAIL_INTAKE_ENABLED: bool = False
    GMAIL_CLIENT_ID: Optional[str] = None
    GMAIL_CLIENT_SECRET: Optional[str] = None
    GMAIL_REDIRECT_URI: str = "http://localhost:8000/v1/mailbox/gmail/callback"
    GMAIL_PUBSUB_TOPIC: Optional[str] = None  # projects/<project>/topics/<topic>
    GMAIL_PUBSUB_SUBSCRIPTION: Optional[str] = None  # projects/<project>/subscriptions/<sub>
    GMAIL_FALLBACK_SYNC_MINUTES: int = 10
    # Where the browser returns after Google sign-in.
    FRONTEND_BASE_URL: str = "http://localhost:3000"
    # Fernet key for the stored Gmail refresh token; empty = AI_CONFIG_ENCRYPTION_KEY.
    MAILBOX_ENCRYPTION_KEY: Optional[str] = None

    # F2.09 candidate comparison and custom export (Excel/PDF). Contact
    # details (email/phone) are never exported.
    EXPORT_MAX_ROWS: int = 500
    # TrueType font with Vietnamese glyphs for PDF export. Empty = search
    # DejaVu Sans (Linux, fonts-dejavu-core) then Arial (Windows).
    PDF_FONT_PATH: Optional[str] = None

    # Import a JD from a public job-posting link (HR still reviews the draft).
    # Empty allowlist = any public host; private/loopback addresses are always refused.
    JD_IMPORT_ENABLED: bool = True
    JD_IMPORT_ALLOWED_HOSTS: list[str] = []
    JD_IMPORT_TIMEOUT_SECONDS: float = 15.0
    JD_IMPORT_MAX_BYTES: int = 3_000_000
    JD_IMPORT_MAX_TEXT_CHARS: int = 30_000

    # CORS
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # Security
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 8  # 8 hours

    # Authentication backend.
    #   "supabase": Supabase Auth issues tokens (default, unchanged behaviour).
    #   "local":    the backend stores scrypt password hashes in PostgreSQL
    #               (app_private.local_credentials) and signs its own HS256
    #               tokens with SUPABASE_JWT_SECRET, which then acts as the
    #               app's JWT secret. Intended for plain PostgreSQL without Supabase.
    AUTH_BACKEND: Literal["supabase", "local"] = "supabase"
    LOCAL_AUTH_MAX_FAILED_ATTEMPTS: int = 5
    LOCAL_AUTH_LOCKOUT_MINUTES: int = 15

    @model_validator(mode="after")
    def _guard_development_shortcuts(self):
        if self.AUTH_BACKEND == "local" and len(self.SUPABASE_JWT_SECRET) < 32:
            raise ValueError("AUTH_BACKEND=local requires SUPABASE_JWT_SECRET of at least 32 random characters")
        # The mock AI returns synthetic, heuristic results. It must never
        # assess real candidates, so it is refused outside development/testing.
        if self.LLM_PROVIDER == "mock" and self.APP_ENV not in ("development", "testing"):
            raise ValueError("LLM_PROVIDER=mock is only allowed when APP_ENV is development or testing")
        if self.RETENTION_OTP_DEV_ECHO and self.APP_ENV not in ("development", "testing"):
            raise ValueError("RETENTION_OTP_DEV_ECHO is only allowed when APP_ENV is development or testing")
        if self.PASSWORD_RESET_DEV_ECHO and self.APP_ENV not in ("development", "testing"):
            raise ValueError("PASSWORD_RESET_DEV_ECHO is only allowed when APP_ENV is development or testing")
        if any(day < 1 for day in self.RETENTION_NOTICE_DAYS):
            raise ValueError("RETENTION_NOTICE_DAYS must contain positive day counts")
        # The public portal accepts files from anyone. Outside development/testing it
        # may only start with a real scanner, a real salt and a usable client address.
        if self.PUBLIC_INTAKE_ENABLED and self.APP_ENV not in ("development", "testing"):
            if self.MALWARE_SCAN_MODE != "clamav":
                raise ValueError("PUBLIC_INTAKE_ENABLED requires MALWARE_SCAN_MODE=clamav outside development/testing")
            if len(self.PUBLIC_INTAKE_IP_SALT) < 16:
                raise ValueError(
                    "PUBLIC_INTAKE_ENABLED requires PUBLIC_INTAKE_IP_SALT of at least 16 random characters"
                )
            if self.PUBLIC_INTAKE_TRUSTED_PROXY_HOPS < 1:
                raise ValueError(
                    "PUBLIC_INTAKE_ENABLED requires PUBLIC_INTAKE_TRUSTED_PROXY_HOPS >= 1 (nginx in front of "
                    "the Next.js proxy); with 0 every candidate shares the proxy's rate-limit bucket"
                )
        if self.INTAKE_API_ENABLED and self.APP_ENV not in ("development", "testing"):
            if self.MALWARE_SCAN_MODE != "clamav":
                raise ValueError("INTAKE_API_ENABLED requires MALWARE_SCAN_MODE=clamav outside development/testing")
        if self.GMAIL_INTAKE_ENABLED and self.APP_ENV not in ("development", "testing"):
            if self.MALWARE_SCAN_MODE != "clamav":
                raise ValueError("GMAIL_INTAKE_ENABLED requires MALWARE_SCAN_MODE=clamav outside development/testing")
            if not (self.MAILBOX_ENCRYPTION_KEY or self.AI_CONFIG_ENCRYPTION_KEY or "").strip():
                raise ValueError(
                    "GMAIL_INTAKE_ENABLED requires MAILBOX_ENCRYPTION_KEY or AI_CONFIG_ENCRYPTION_KEY outside development/testing"
                )
        return self


settings = Settings()
