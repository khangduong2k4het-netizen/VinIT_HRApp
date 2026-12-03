
from pydantic_settings import BaseSettings, SettingsConfigDict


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
    SUPABASE_URL: str | None = None
    SUPABASE_ANON_KEY: str | None = None
    SUPABASE_SERVICE_ROLE_KEY: str | None = None
    # Legacy HS256 verification only. Projects using asymmetric signing keys
    # (for example ES256) are verified through JWKS derived from SUPABASE_URL.
    SUPABASE_JWT_SECRET: str = ""
    SUPABASE_JWT_ISSUER: str | None = None
    SUPABASE_JWKS_URL: str | None = None
    SUPABASE_JWKS_CACHE_SECONDS: int = 300

    # Disabled by default. Set a unique random token only during first-admin
    # setup, over HTTPS and a restricted network; remove it afterwards.
    ADMIN_BOOTSTRAP_TOKEN: str = ""

    # Storage (local or Supabase)
    STORAGE_BACKEND: str = "local"  # "local" or "supabase"
    LOCAL_STORAGE_PATH: str = "./storage"
    SUPABASE_STORAGE_BUCKET_CV: str = "cv-originals"
    SUPABASE_STORAGE_BUCKET_EXTRACTED: str = "cv-extracted-text"

    # Public listing is deliberately off by default; HR must review every OPEN JD.
    PUBLIC_CAREERS_ENABLED: bool = False
    # Synthetic-only end-to-end test: NEVER accept real data yet.
    PUBLIC_CAREERS_TEST_INTAKE_ENABLED: bool = False
    # Chỉ ở chế độ thử nghiệm: nhận tệp khi ClamAV không chạy, thay vì từ chối.
    # Mặc định TẮT, và KHÔNG có tác dụng nếu PUBLIC_CAREERS_TEST_INTAKE_ENABLED
    # đang tắt — nên production không thể vô tình bật riêng cờ này mà nhận tệp
    # không quét. Khi bật, mỗi lần nhận tệp phải kèm dấu "chưa quét virus" để
    # HR nhìn thấy, và phải ghi vào audit.
    PUBLIC_CAREERS_UNSCANNED_FILES_ENABLED: bool = False
    CLAMAV_UNIX_SOCKET: str = ""
    # Mặc định TẮT: /health/ready báo trạng thái máy quét nhưng không trả 503 khi
    # máy quét chết. Bật cờ này nếu muốn load balancer rút backend khi thiếu máy
    # quét — chỉ nên bật ở môi trường mà mọi request đều cần quét.
    READINESS_REQUIRE_CLAMAV: bool = False
    GMAIL_TEST_INGEST_ENABLED: bool = False
    GMAIL_TEST_TOKEN_FILE: str = ""
    # Synthetic-only: use Gmail spam/trash labels without independent spamd.
    GMAIL_TEST_GMAIL_SPAM_ONLY: bool = False
    SPAMD_UNIX_SOCKET: str = ""

    # --- Nhận CV thật từ hộp thư tuyển dụng (IMAP) -------------------------
    #
    # Cố ý là IMAP chứ không phải OAuth/Gmail API: chỉ cần một App Password,
    # không cần consent screen, client JSON, token 0600, callback HTTPS hay
    # endpoint công khai. Đó là toàn bộ phần khó nhất của luồng OAuth, và nó
    # không mang lại gì cho một cron chạy mỗi 2 phút.
    #
    # Mặc định TẮT, và tách khỏi `GMAIL_TEST_*`: hai luồng khác nhau về bản
    # chất. Luồng test chỉ nhận thư có marker `[HRA-TEST] ` và ghi đè danh tính
    # bằng hằng số; luồng này nhận thư thật và dùng danh tính thật. Dùng chung
    # một cờ là cách để bật luồng test rồi vô tình nhận dữ liệu thật.
    MAIL_INTAKE_ENABLED: bool = False
    MAIL_INTAKE_IMAP_HOST: str = "imap.gmail.com"
    MAIL_INTAKE_IMAP_PORT: int = 993
    MAIL_INTAKE_IMAP_USER: str = ""
    #: App Password. Đọc từ biến môi trường, không bao giờ ghi vào DB hay log.
    MAIL_INTAKE_IMAP_PASSWORD: str = ""
    #: Hộp thư để đọc. Gmail coi `INBOX` là mọi thư tới.
    MAIL_INTAKE_MAILBOX: str = "INBOX"
    #: Chỉ đọc thư trong bao nhiêu ngày gần đây. Chặn cron lần đầu quét cả hộp
    #: thư nhiều năm và nhập hàng nghìn hồ sơ cũ trong một lần chạy.
    MAIL_INTAKE_LOOKBACK_DAYS: int = 2
    #: Số thư tối đa xử lý mỗi lần chạy, để một lần chạy không chạy quá lâu
    #: (cron 2 phút mà một lần chạy 10 phút thì các lần sau chồng lên nhau).
    MAIL_INTAKE_BATCH_LIMIT: int = 25
    #: Nhận CV ngay cả khi KHÔNG có ClamAV.
    #:
    #: Mặc định TẮT và nên giữ như vậy. CV là tệp do người lạ gửi. Không quét
    #: được thì để thư nằm trong hàng đợi cho HR tải tay — chậm một chút, nhưng
    #: không đưa tệp chưa kiểm vào hệ thống.
    MAIL_INTAKE_ALLOW_UNSCANNED: bool = False

    # Keep withdrawal available whenever existing consents depend on it.
    TALENT_POOL_STORAGE_READY: bool = False
    TALENT_POOL_REDISCOVERY_ENABLED: bool = False

    # Synthetic-only demo; refused outside testing/development even if enabled.
    CAREERS_DEMO_ENABLED: bool = False

    # File upload limits
    MAX_FILE_SIZE_BYTES: int = 10_000_000  # 10 MB
    MAX_FILES_PER_BATCH: int = 50
    MAX_BATCH_SIZE_BYTES: int = 250_000_000  # 250 MB

    # AI/LLM
    LLM_PROVIDER: str = "local"  # local/openai/azure/compatible labels; same OpenAI-compatible transport
    LLM_PROVIDER_NAME: str | None = None
    LLM_MODEL_NAME: str = "vinuni/hra-llm-7b"
    LLM_API_BASE: str | None = None
    LLM_API_KEY: str | None = None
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
    #: Khi route chính hết quota, có được chấm bằng model dự phòng không.
    #:
    #: Mặc định KHÔNG. Đo trên production: cùng một CV, model chính ra độ phủ
    #: 0.89 và model dự phòng ra 0.30 — không phải vì ứng viên khác đi, mà vì
    #: hai model thận trọng khác nhau. Một kết quả như vậy không so sánh được
    #: với phần còn lại của bảng xếp hạng, nên dù có gắn cờ cảnh báo thì nó vẫn
    #: là một con số sai nằm cạnh những con số đúng.
    #:
    #: Tắt đường này thì hồ sơ được hoãn (DEFERRED) và tự chấm lại khi quota về
    #: — chậm hơn, nhưng không sinh ra kết quả phải bỏ đi.
    #:
    #: Bật lên (`true`) chỉ nên làm khi các route dự phòng dùng **cùng model**
    #: (ví dụ hai khoá API của cùng một nhà cung cấp). Đổi nhà cung cấp là đổi
    #: cách chấm, không phải đổi đường mạng.
    #: Có cho phép một lần chấm chạy tiếp trên route dùng **model khác** không.
    #:
    #: Mặc định KHÔNG, và đây là bất biến quan trọng hơn cả chuyện quota: đo trên
    #: production, cùng một CV cho ra độ phủ 0.89 ở model chính và 0.30 ở model
    #: dự phòng. Hai model thận trọng khác nhau, nên kết quả không so sánh được
    #: với phần còn lại của bảng xếp hạng — gắn cờ cảnh báo không sửa được điều
    #: đó, nó chỉ dán nhãn lên một con số sai.
    #:
    #: Route dự phòng dùng ĐÚNG model chính (ví dụ hai khoá API của cùng một nhà
    #: cung cấp) vẫn được phép tự động — đó là đổi đường mạng, không phải đổi
    #: cách chấm.
    #:
    #: Bật `true` chỉ để chấp nhận đánh đổi: có kết quả ngay, biết là nó không
    #: cùng thước đo, và phải chấm lại.
    LLM_ALLOW_MODEL_SWITCH: bool = False
    #: Giữ cho tương thích với cấu hình cũ; `LLM_ALLOW_MODEL_SWITCH` mới là cờ
    #: quyết định. Đặt `true` ở đây cũng tương đương bật đổi model khi hết quota.
    LLM_FALLBACK_ON_QUOTA: bool = False
    #: Số lần thử lại một tác vụ bị hoãn vì hết quota, tính từ lần đầu tiên.
    #: Sau ngưỡng này hồ sơ chuyển sang trạng thái cần người xem, để một sự cố
    #: quota kéo dài không âm thầm giữ hồ sơ trong hàng đợi mãi mãi.
    LLM_QUOTA_DEFER_MAX_ATTEMPTS: int = 8
    #: Thời gian chờ trước lần thử lại thứ n, tính bằng phút, theo cấp số nhân.
    #: Lần 1 chờ 2 phút, lần 2 chờ 4, lần 3 chờ 8… tối đa
    #: `LLM_QUOTA_DEFER_MAX_MINUTES`.
    LLM_QUOTA_DEFER_BASE_MINUTES: int = 2
    LLM_QUOTA_DEFER_MAX_MINUTES: int = 120
    #: Chấm 3 lần rồi lấy đa số, cho những hồ sơ đứng đầu bảng xếp hạng.
    #:
    #: Đo trên production: cùng một CV, cùng rubric, hai lần chấm cùng model vẫn
    #: cho kết luận khác nhau ở tiêu chí Testing. Với model xác suất, "chấm một
    #: lần rồi tin" nghĩa là kết quả phụ thuộc vào lần chấm, không phụ thuộc vào
    #: ứng viên.
    #:
    #: Tắt mặc định vì đắt gấp ba, và phần lớn hồ sơ bị loại ở vòng đầu — không
    #: ai đọc kết quả ba lần chấm của chúng. Bật `SELF_CONSISTENCY_TOP_N` để chỉ
    #: trả giá cho nhóm sắp được quyết định.
    SELF_CONSISTENCY_ENABLED: bool = False
    SELF_CONSISTENCY_TOP_N: int = 20

    # Matching/Scoring. Bump these versions whenever prompt, scoring or rule
    # behaviour changes; assessment fingerprints include them so old results
    # are never silently mixed with new behaviour.
    ASSESSMENT_POLICY_VERSION: str = "assessment-v2.0"
    MATCHING_POLICY_VERSION: str = "matching-v2.1"
    RANKING_POLICY_VERSION: str = "ranking-v2.0"
    # v2.2: prompt mặc định coi JD là tiếng Việt (trước đây câu mở đầu nói
    # "most JDs will be English", đẩy model về phía tiếng Anh với một trường
    # đại học Việt Nam). Bump để log phân biệt được bộ tiêu chí nào sinh từ
    # prompt cũ.
    CRITERIA_PROMPT_VERSION: str = "criteria-prompt-v2.2"
    PROFILE_PROMPT_VERSION: str = "profile-prompt-v2.0"
    MATCHING_PROMPT_VERSION: str = "matching-prompt-v2.0"
    #: v1.5: (a) tách tên tiêu chí theo "+", (b) gộp bằng chứng nhiều chunk cho
    #: tiêu chí ghép + không chấp nhận nửa vế, (c) luật âm cho CV tự phủ định,
    #: và loại câu "move away from X" khỏi bằng chứng dương.
    #:
    #: PHẢI bump: fingerprint của assessment chứa hằng số này. Không bump thì
    #: hồ sơ đã chấm bằng luật cũ sẽ được coi là "đã chấm" và **tái sử dụng** —
    #: chấm lại không có tác dụng gì, kể cả sau khi xoá dữ liệu, vì fingerprint
    #: vẫn trùng.
    DETERMINISTIC_RULES_VERSION: str = "deterministic-rules-v1.8"
    MANDATORY_CRITERIA_WEIGHT_DEFAULT: float = 0.7
    NICE_TO_HAVE_WEIGHT_DEFAULT: float = 0.3
    MIN_EVIDENCE_COVERAGE: float = 0.7
    #: Ngưỡng độ phủ riêng cho nhóm MUST_HAVE.
    #:
    #: `MIN_EVIDENCE_COVERAGE` là ngưỡng cho **toàn bộ** rubric, và nó từng là
    #: điều kiện duy nhất để một hồ sơ được xếp hạng — cùng với một luật cứng
    #: "còn tiêu chí MUST_HAVE nào UNCLEAR thì cả hồ sơ cần HR xác minh". Luật
    #: cứng đó không đo được câu hỏi thật ("must-have đã đủ rõ chưa"), nên một
    #: tiêu chí nặng 25% chưa rõ làm hồ sơ có 3/4 must-have rõ vẫn không có số
    #: thứ hạng. Ngưỡng này thay luật cứng: hồ sơ chỉ cần HR khi phần MUST_HAVE
    #: của nó chưa đủ rõ, và "đủ rõ" là một số đo được.
    #:
    #: Đặt bằng `MIN_EVIDENCE_COVERAGE` là giữ nguyên hành vi cũ ở mức chặt
    #: nhất mà vẫn đo được; hạ xuống thì hồ sơ thiếu một tiêu chí must-have nhẹ
    #: vẫn lên bảng xếp hạng (có gắn cờ riêng để HR thấy).
    MIN_MANDATORY_COVERAGE: float = 0.7
    STRONG_MATCH_SCORE: int = 100
    MATCH_SCORE: int = 80
    NO_MATCH_SCORE: int = 0

    # Legacy compatibility settings, NOT worker activation controls after 00019.
    # Managed BGE is OFF by default in ai_runtime_controls and is pinned per job.
    SEMANTIC_RETRIEVAL_ENABLED: bool = False
    # Legacy only: managed worker activation is controlled by the database.
    ALLOW_MANAGED_BGE_ROUTING: bool = False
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
    # Legacy flags/model paths are not worker activation controls after 00019;
    # managed selections in the database are authoritative.
    ALLOW_MANAGED_LTR_ROUTING: bool = False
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
    # app.services.langfuse_observability.
    LANGFUSE_ENABLED: bool = False
    LANGFUSE_PUBLIC_KEY: str | None = None
    LANGFUSE_SECRET_KEY: str | None = None
    LANGFUSE_HOST: str | None = None
    LANGFUSE_BASE_URL: str | None = None
    LANGFUSE_ENVIRONMENT: str | None = None
    LANGFUSE_RELEASE: str | None = None
    LANGFUSE_SAMPLE_RATE: float = 1.0
    LANGFUSE_CAPTURE_CONTENT: bool = False
    #: ID project trong URL Langfuse (``/project/<id>/traces/<trace>``). Không có
    #: thì nút "mở trace" ẩn — thà không có nút còn hơn một liên kết sai.
    LANGFUSE_PROJECT_ID: str | None = None

    # Retention
    RETENTION_MONTHS: int = 12

    # CORS
    CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # Security
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 8  # 8 hours


settings = Settings()
