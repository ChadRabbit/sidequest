# Verified Architecture & Compliance Guide for "Sidequest"

### 1. Free Job-Posting APIs & Feeds

#### Public ATS Board Endpoints (Company-Specific, Free, No Auth)
*   **Greenhouse**: `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true`. Unauthenticated public read, cached via CDN. Returns full job descriptions, departments, and offices. Rate limits: Soft throttling on rapid bursts; returns HTTP 429 if abused ([Greenhouse Job Board API](https://developers.greenhouse.io/job-board.html)). Global & India coverage: High among multinational tech companies and funded startups with Indian entities. Terms: Intended for candidate discovery on public boards.
*   **Lever**: `GET https://api.lever.co/v0/postings/{company}?mode=json`. Unauthenticated public JSON. Rate limit: ~10 req/s ([Lever Postings API](https://hire.lever.co/developer/documentation)). Strong India presence across global tech firms.
*   **Ashby**: `GET https://api.ashbyhq.com/posting-api/job-board/{organizationName}`. Unauthenticated public JSON. Pass `includeCompensation=true` to pull structured salary bands ([Ashby Job Posting API](https://developers.ashbyhq.com/reference/jobpostinglist)). Widely adopted by high-growth AI and infrastructure startups.
*   **SmartRecruiters**: `GET https://api.smartrecruiters.com/v1/companies/{companyIdentifier}/postings`. Unauthenticated public GET. Rate limits: 10 req/s, 8 concurrent requests, max 100 results/page ([SmartRecruiters Posting API](https://dev.smartrecruiters.com/customer-api/live-docs/posting-api/)). Enterprise & India tech coverage.
*   **Workable**: `GET https://apply.workable.com/api/v1/widget/accounts/{shortcode}` or `https://apply.workable.com/api/v3/accounts/{shortcode}/jobs`. Unauthenticated JSON ([Workable Documentation](https://workable.readme.io/)). Moderate India coverage.
*   **Recruitee**: `GET https://{company}.recruitee.com/api/offers/`. Unauthenticated public JSON ([Recruitee API Docs](https://docs.recruitee.com/)). Primarily European/remote startups.

#### Aggregator & Open Feeds
*   **Adzuna**: `GET https://api.adzuna.com/v1/api/jobs/in/search/1?app_id={ID}&app_key={KEY}`. Free developer tier (up to 250–1,000 calls/month). Dedicated India endpoint (`country=in`). Terms: Mandatory attribution ("Jobs by Adzuna") with direct backlinks; non-commercial license for free tier ([Adzuna Developer Portal](https://developer.adzuna.com/)).
*   **Remotive**: `GET https://remotive.com/api/remote-jobs`. No auth required. Returns global remote tech roles with worldwide/India geographic tags. Terms: Attribution requested ([Remotive API](https://remotive.com/api/remote-jobs)).
*   **Arbeitnow**: `GET https://www.arbeitnow.com/api/job-board-api`. Free unauthenticated JSON feed with remote/global flags. Terms: Creative Commons attribution ([Arbeitnow API](https://www.arbeitnow.com/api/job-board-api)).
*   **Himalayas**: `GET https://himalayas.app/jobs/api`. Free public REST API with pagination for remote engineering roles. Terms: Attribution backlink required ([Himalayas API](https://himalayas.app/jobs/api)).
*   **RemoteOK**: `GET https://remoteok.com/api`. Free JSON feed. No auth. Terms: Client must cache feed locally for at least 12 hours; explicit backlink attribution required ([RemoteOK API](https://remoteok.com/api)).
*   **The Muse**: `GET https://www.themuse.com/api/public/jobs`. Free tier: 20 req/min without key; up to 500 req/hr with free API key. Primarily US tech roles ([The Muse API](https://www.themuse.com/developers/api/v2)).
*   **Jobicy**: `GET https://jobicy.com/api/v2/remote-jobs`. Free unauthenticated feed; max 50 jobs/request; limit 60 req/min. Global remote filtering ([Jobicy Remote Jobs API](https://jobicy.com/jobs-rss-feed)).
*   **USAJobs**: `GET https://developer.usajobs.gov/API-Reference/GET-api-Search`. Requires free `Authorization-Key` and email header. Strictly US federal employment; zero India coverage ([USAJobs Developer Portal](https://developer.usajobs.gov/)).
*   **Hacker News "Who is hiring?" via Algolia**: `GET https://hn.algolia.com/api/v1/search_by_date?tags=comment,story_{story_id}`. Unauthenticated, 10,000 req/hr. Highest-signal free source for Forward Deployed Engineer (FDE) and AI engineer roles with worldwide/India remote terms ([Hacker News Algolia API](https://hn.algolia.com/api)).
*   **Indian Official Sources**: The Ministry of Labour & Employment's [National Career Service (NCS)](https://www.ncs.gov.in) restricts programmatic vacancy APIs to authorized e-governance MoU partners (e-Shram, SIDH). Public aggregates are published via [Open Government Data Platform India](https://data.gov.in) with a free API key.

---

### 2. Free Salary Data Sources (Real Numbers)

*   **US DOL H-1B LCA Disclosure Data**:
    *   *Location*: Published quarterly and annually by the Office of Foreign Labor Certification ([DOL OFLC Performance Data](https://www.dol.gov/agencies/eta/foreign-labor/performance)).
    *   *Cadence*: Quarterly cumulative releases (Q1–Q4) and annual consolidated CSVs.
    *   *Fields*: `EMPLOYER_NAME`, `SOC_TITLE`, `JOB_TITLE`, `WAGE_RATE_OF_PAY_FROM`, `WAGE_RATE_OF_PAY_TO`, `WAGE_UNIT_OF_PAY`, `PREVAILING_WAGE`, `WORKSITE_CITY`, `WORKSITE_STATE`, `CASE_STATUS`. Provides legal, non-anonymized base salaries paid to foreign tech hires.
*   **US BLS Occupational Employment and Wage Statistics (OEWS)**:
    *   *Location & API*: [BLS OEWS Datasets](https://www.bls.gov/oes/) and [BLS Public Data API v2](https://www.bls.gov/developers/api_signature_v2.htm).
    *   *Cadence & Limits*: Annual updates. Free API: 25 queries/day unauthenticated; 500 queries/day with free registration key. Contains median, 10th, 25th, 75th, and 90th percentile wages for SOC `15-1252` (Software Developers).
*   **Official Indian Salary Datasets**:
    *   *MoSPI Periodic Labour Force Survey (PLFS)*: Annual unit-level microdata available at [MoSPI Microdata Archive](https://microdata.gov.in) and [Ministry of Statistics](https://www.mospi.gov.in). Contains recorded monthly earnings across industry (NIC) and occupation (NCO) classifications.
    *   *Labour Bureau*: Publishes annual Wage Rate Index reports via [Labour Bureau India](https://labourbureau.gov.in).
*   **Pay-Transparency Laws Enforcing Salary Ranges**:
    *   *United States*: Mandatory salary ranges on postings enforced across California ([CA SB 1162](https://leginfo.legislature.ca.gov/faces/billNavClient.xhtml?bill_id=202120220SB1162)), Colorado ([Equal Pay Act](https://cdle.colorado.gov/equalpaytransparency)), Washington State, New York State/NYC, Hawaii, Illinois, Minnesota, Maryland, Vermont, Massachusetts, and New Jersey. Remote postings reachable by candidates in these jurisdictions must publish good-faith salary ranges.
    *   *European Union*: Directive (EU) 2023/970 mandates salary ranges in job vacancies and bans applicant salary history across all member states with a transposition deadline of **June 7, 2026** ([EU Pay Transparency Directive 2023/970](https://eur-lex.europa.eu/eli/dir/2023/970/oj)).

---

### 3. Free Sources for Course & Certification Signal

*   **Class Central**: [Class Central](https://www.classcentral.com) aggregates course reviews, rankings, and provider catalogs. No open public REST API; catalog discovery is maintained through public sitemaps and subject feeds.
*   **Coursera & edX Catalog APIs**:
    *   *Coursera*: The legacy `api.coursera.org/api/courses.v1` endpoint is deprecated for open harvesting; official access requires enterprise OAuth 2.0 partnerships ([Coursera Developer Terms](https://www.coursera.org/about/terms)).
    *   *edX*: Public discovery APIs on edX.org are restricted to internal/partner usage; Open edX instances run the open-source Discovery service ([Open edX Course Discovery](https://github.com/openedx/course-discovery)), while edX.org maintains public RSS course feeds (`/api/v2/report/course-feed/rss`).
*   **YouTube Data API v3**:
    *   *Quota*: 10,000 free units/day per Google Cloud project ([YouTube Data API Overview](https://developers.google.com/youtube/v3/getting-started)).
    *   *Cost Calculation*: Video searches cost 100 units (100 searches/day); video metadata lookups cost 1 unit (10,000 lookups/day). Tracks interview walkthroughs, course lectures, and review engagement.
*   **Stack Exchange API**:
    *   *Endpoint*: `https://api.stackexchange.com/2.3/` ([Stack Exchange API Documentation](https://api.stackexchange.com/docs)).
    *   *Limits*: 300 req/day per IP without a key; 10,000 req/day with a free registered application key. Max 30 req/s burst limit (`backoff` payload parameter must be honored).
*   **GitHub REST & GraphQL API**:
    *   *Limits*: REST: 60 req/hr unauthenticated; 5,000 req/hr with free Personal Access Token ([GitHub REST Rate Limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)). GraphQL: 5,000 points/hr ([GitHub GraphQL API](https://docs.github.com/en/graphql)). Evaluates open-source syllabus popularity, interview repos, and tooling trends.
*   **Reddit Data API**:
    *   *Limits & Terms*: Free tier provides **100 queries/minute per OAuth client ID** (10 QPM unauthenticated) ([Reddit Data API Wiki](https://support.reddithelp.com/hc/en-us/articles/16160319875092-Reddit-Data-API-Wiki)). Free tier strictly permits non-commercial personal tools and research; explicitly bans using extracted data to train AI models.
*   **Telegram API (Telethon / MTProto)**:
    *   *Terms*: Free access via `api_id` and `api_hash` generated at `my.telegram.org` ([Telegram API Terms](https://core.telegram.org/api/terms)).
    *   *Rate Limits*: Governed by `FloodWaitError(seconds)` exceptions requiring dynamic sleeps ([Telethon FloodWait Documentation](https://docs.telethon.dev/)). Non-spam reading of public channels and interview discussion groups is permitted.

---

### 4. Compliant, Resilient Crawling Best Practices

*   **Robots Exclusion Protocol ([RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html))**: Adhere strictly to `User-agent`, `Allow`, and `Disallow` directives. Respect `Crawl-delay` where specified by secondary engines.
*   **Conditional Requests & Caching**: Transmit `If-None-Match` (with `ETag`) and `If-Modified-Since` (with `Last-Modified`). On HTTP 304 Not Modified, bypass payload download. Implement RFC 9111 HTTP client-side cache expiration.
*   **Sitemap Processing**: Parse `/sitemap.xml` indexes and check `<lastmod>` timestamps to avoid redundant polling.
*   **Backoff & Rate Limiting**: On HTTP 429 (Too Many Requests) or 503 (Service Unavailable), read the `Retry-After` header. If absent, apply exponential backoff with full jitter: $t = \min(t_{\max}, \text{Uniform}(0, t_{\text{base}} \times 2^{\text{attempt}}))$.
*   **User-Agent Identification**: Identify the agent transparently:  
    `User-Agent: Sidequest/1.0 (+https://github.com/owner/sidequest; bot@example.org)`.
*   **AI Crawler Rules**:
    *   Respect the [`llms.txt`](https://llmstxt.org) standard: fetch `/llms.txt` or `/llms-full.txt` when present for structured markdown summaries.
    *   Respect AI preference declarations in `robots.txt` (`GPTBot`, `ClaudeBot`, `PerplexityBot`, `CCBot`) and draft standards like IETF AI Preferences (`draft-romm-aipref`).
*   **Major Job Sites Terms of Service (Automated Access)**:
    *   *LinkedIn*: Section 8.2 strictly prohibits scraping, crawling, or automated access without prior written consent ([LinkedIn User Agreement](https://www.linkedin.com/legal/user-agreement)).
    *   *Naukri.com*: Clause 7 explicitly bans deep-linking, page-scraping, robots, or automated algorithms from accessing portal data ([Naukri Terms of Use](https://www.naukri.com/termsconditions)).
    *   *Indeed*: Section 2 explicitly prohibits automated querying, scraping, or spidering of postings ([Indeed Terms of Service](https://www.indeed.com/legal)).

---

### 5. Bot Detection Mechanisms & Local Testing Labs

#### Fingerprinting Vectors (For Self-Test Lab Diagnostic Design)
*   **TLS Fingerprinting (JA3 & JA4+)**: Analyzes TLS `ClientHello` attributes (ciphers, extensions, elliptic curves). Modern WAFs utilize the open-source **JA4+** suite ([FoxIO JA4+ GitHub](https://github.com/FoxIO-LLC/ja4)), generating human-readable hashes (e.g., `t13d1516h2_...`) that instantly flag Python `urllib`/`requests` or vanilla Go binaries attempting to mimic desktop browsers.
*   **HTTP/2 Fingerprinting**: Evaluates `SETTINGS` frames, window updates, priority trees, and pseudo-header sequences (`:method`, `:authority`, `:scheme`, `:path`).
*   **Browser Runtime & CDP Signals**: Checks for `navigator.webdriver === true`, Chrome DevTools Protocol leaks (`Runtime.enable`), ChromeDriver automation artifacts (e.g., `cdc_` variables), `navigator.plugins` array discrepancies, and WebGL unmasked renderer strings.
*   **Behavioral Dynamics**: Analyzes mouse path entropy (linear jumps vs. human Bézier curves), keystroke flight/dwell intervals, and scroll physics.
*   **Cloudflare Turnstile & Bot Management**: Employs client-side telemetry, non-interactive Web Worker Proof-of-Work (PoW), and IP reputation heuristics ([Cloudflare Turnstile](https://developers.cloudflare.com/turnstile/)) to generate a 1–99 Bot Score.
*   **Legitimate Identity Verification**:
    *   *Verified Bot Programs*: Cloudflare Verified Bots directory for approved search and research crawlers.
    *   *IETF [RFC 9421](https://www.rfc-editor.org/rfc/rfc9421.html) (HTTP Message Signatures)*: The formal standard for end-to-end cryptographic request signing using `Signature` and `Signature-Input` headers with Ed25519 or ECDSA keys, providing verifiable identity without spoofed headers.

#### Open-Source Local Detection Labs
*   **FingerprintJS BotD (`@fingerprintjs/botd`)**: Open source under the **MIT License** ([BotD GitHub](https://github.com/fingerprintjs/botd)). Detects Puppeteer, Selenium, Playwright, and headless environments.
*   **CreepJS (`abrahamjuliot/creepjs`)**: Open source under the **MIT License** ([CreepJS GitHub](https://github.com/abrahamjuliot/creepjs)). Audits browser feature tampering, worker scope, canvas/audio noise, and CDP execution anomalies.
*   **Sannysoft Bot Test**: Open-source test suite under the **MIT License** ([brotector/bot.sannysoft.com](https://github.com/brotector/bot.sannysoft.com)).

---

### 6. Free Local LLM Options on Apple Silicon (24 GB Unified RAM)

#### Hardware Allocation
On a 24 GB M-series Mac, macOS and system graphics reserve ~5–6 GB, leaving ~18–19 GB of usable unified memory for model weights and KV cache.

#### Recommended Models for Structured JSON & Tool Calling
1.  **Qwen 2.5 14B Instruct**:
    *   *Footprint*: ~9.0 GB in 4-bit (`Q4_K_M`) or ~11.5 GB in 5-bit (`Q5_K_M`) ([Qwen2.5-14B-Instruct](https://huggingface.co/Qwen/Qwen2.5-14B-Instruct)). Leaves 7–9 GB for a 32k–64k context KV cache.
    *   *Benchmark Performance*: On the [Berkeley Function-Calling Leaderboard (BFCL)](https://gorilla.cs.berkeley.edu/leaderboard.html), `Qwen2.5-14B-Instruct-FC` ranks among the highest open-weights models, matching commercial lightweight models (GPT-4o-mini) in AST parameter validation and multi-turn tool calling.
2.  **Llama 3.1 8B Instruct**:
    *   *Footprint*: ~4.9 GB in 4-bit (`Q4_K_M`) or ~8.5 GB in 8-bit (`Q8_0`) ([Llama-3.1-8B-Instruct](https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct)).
    *   *Benchmark Performance*: Highly competitive function-calling scores on BFCL with fast Metal inference (>50 tok/s). Its compact size leaves ample headroom for concurrent local embedding models (`nomic-embed-text`) and vector stores.
3.  **Mistral NeMo 12B Instruct**:
    *   *Footprint*: ~7.5 GB (`Q4_K_M`) with native 128k context support ([Mistral-Nemo-Instruct-2407](https://huggingface.co/mistralai/Mistral-Nemo-Instruct-2407)). Strong schema adherence using native tool-call delimiters.

#### Local Runtimes
*   **Ollama**: Supports native constrained JSON decoding via `format: "json"` or Pydantic JSON schemas via the API ([Ollama Structured Outputs](https://ollama.com/blog/structured-outputs)).
*   **MLX-LM**: Native Apple Silicon framework using Metal Unified Memory zero-copy architectures ([Apple MLX-LM](https://github.com/ml-explore/mlx-examples/tree/main/llms)) with Outlines or Instructor for grammar-guided JSON extraction.
