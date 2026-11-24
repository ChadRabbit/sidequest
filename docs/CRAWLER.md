# Sidequest Job-Data Collection Architecture

> **Research & Study Notice:** This architecture and pipeline is designed exclusively for personal career-pivot research and educational software engineering study. It is engineered to operate strictly at low volume on a local workstation for a single local user, and must not be replicated, distributed, or pointed at websites whose Terms of Service or policy guidelines prohibit automated access or data collection.

---

## 1. Architectural Overview

Sidequest collects job postings to perform targeted skill-gap analysis, market demand modeling, and interview preparation planning for an individual practitioner transitioning career tracks. Rather than operating as an aggressive, high-throughput web scraper, Sidequest’s data collection pipeline is designed with a **compliance-first, polite-by-construction** philosophy.

The system is structured as a multi-stage defense-in-depth pipeline:
1. **Source Tiering**: Prefers direct machine-readable public ATS APIs and structured aggregator feeds before ever touching DOM career pages.
2. **Polite Governance**: Funnels all third-party outbound HTTP requests through a single choke-point (`crawl.py`) enforcing RFC 9309 `robots.txt`, per-host rate-limiting with random jitter, freshness caching, conditional HTTP GETs (`304 Not Modified`), and automatic challenge circuit breakers.
3. **Transport Hardening**: Uses an SSRF-safe networking layer (`net.py`) that pre-resolves DNS, blocks private and reserved IP spaces, pins sockets to vetted public IPs, and validates every redirect hop to defeat DNS rebinding.
4. **Local Diagnostic Verification**: Employs an offline detection lab (`detectlab.py`) to inspect and understand client automation signatures against synthetic fixtures without probing third-party sites.

```text
+-------------------------------------------------------------------------+
|                        INGESTION & EXTRACTION                           |
|  +--------------------+  +----------------------+  +-----------------+  |
|  | Public ATS APIs    |  | Extra Structured     |  | Playwright      |  |
|  | (agents/market.py) |  | Feeds                |  | career-site-    |  |
|  +---------+----------+  | (agents/jobsources.py|  | scraper adapter |  |
|            |             +----------+-----------+  +--------+--------+  |
|            |                        |                       |           |
|            |             +----------v-----------+           |           |
|            |             | DOM Extraction +     |           |           |
|            |             | Self-Healing Recipes |           |           |
|            |             | (agents/domjobs.py)  |           |           |
|            +-------------+----------+-----------+-----------+           |
+-------------------------------------|-----------------------------------+
                                      v
+-------------------------------------------------------------------------+
|                POLITE CRAWLER CORE (agents/crawl.py)                    |
|  - Honest UA ("Sidequest/0.3 ...")     - Conditional GET (ETag / 304)   |
|  - RFC 9309 robots.txt + Crawl-delay   - Freshness cache (http_cache)   |
|  - Per-host spacing (2s + jitter)      - 429/503 Retry-After & backoff  |
|  - Challenge circuit-breaker -> host_state.blocked_until (+24h)         |
+-------------------------------------|-----------------------------------+
                                      v
+-------------------------------------------------------------------------+
|                  SSRF-SAFE TRANSPORT (net.py: safe_get)                 |
|  - Public http(s) only   - DNS CIDR validation   - Pinned-IP socket     |
+-------------------------------------|-----------------------------------+
                                      v
+-------------------------------------------------------------------------+
|           SQLITE STORAGE (postings, http_cache, crawl_log, host_state)  |
+-------------------------------------------------------------------------+
                  ^
                  | (offline diagnostics & signal evaluation)
+-----------------+-------------------------------------------------------+
|                  DETECTION LAB (agents/detectlab.py)                    |
+-------------------------------------------------------------------------+
```

---

## 2. Layer-by-Layer Breakdown

### 2.1 Public ATS APIs (`backend/src/sidequest/agents/market.py`)

The primary ingestion strategy targets first-party public endpoints exposed by modern Applicant Tracking Systems (ATS). Because employers configure these endpoints specifically to distribute open vacancies publicly to candidate portals and job boards, data is delivered as clean, structured JSON without HTML scraping, session authentication, or anti-bot friction.

- **Primary Adapters**:
  - **Greenhouse**: Ingests `https://boards-api.greenhouse.io/v1/boards/{org}/jobs?content=true` to retrieve full job descriptions, departments, and office locations.
  - **Lever**: Calls `https://api.lever.co/v0/postings/{org}?mode=json` to collect plain-text job postings and categorized requirement lists.
  - **Ashby**: Reads `https://api.ashbyhq.com/posting-api/job-board/{org}` including compensation data when published.
- **Normalization & Skill Extraction**:
  Raw listings are parsed and stored in the unified `postings` table:
  ```sql
  CREATE TABLE IF NOT EXISTS postings (
    id TEXT PRIMARY KEY,
    board TEXT NOT NULL,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    location TEXT,
    text TEXT,
    skills TEXT,
    fetched_at TEXT NOT NULL
  );
  ```
  Job text is analyzed via `extract_skills_batch` to populate structured JSON according to the `PostingSkills` model:
  - `must_have`: Critical required proficiencies and languages.
  - `nice_to_have`: Desirable qualifications and secondary tooling.
  - `certifications`: Recognized industry credentials explicitly cited (e.g., AWS Solutions Architect, CKS).
  - `seniority`: Level classification (e.g., Entry, Mid, Senior, Staff, Lead).
  - `remote_ok`: Boolean indicating distributed or remote work eligibility.
- **Gap Computation**:
  The market agent contrasts aggregate demand scores against the user's verified abilities in the `skills` table, recording delta priorities into `gaps(skill, demand, have, priority, why, updated_at)`.

### 2.2 Extra Structured Feeds (`backend/src/sidequest/agents/jobsources.py`)

To expand visibility beyond a fixed set of enterprise ATS organizations, `agents/jobsources.py` introduces modular secondary feeds that adhere to the same schema:

- **Aggregator Connectors**:
  - **Hacker News ("Who is hiring?")**: Discovers the monthly hiring thread via Algolia search (`hn.algolia.com/api/v1/search_by_date`) and parses top-level submission comments using the official Firebase API (`hacker-news.firebaseio.com/v0/item/{id}.json`).
  - **Remote Developer Feeds**: Connectors for Remotive (`remotive.com/api/remote-jobs`), Himalayas (`himalayas.app/jobs/api`), Jobicy (`jobicy.com/api/v2/remote-jobs`), RemoteOK (`remoteok.com/api`), and Arbeitnow (`arbeitnow.com/api/job-board-api`).
  - **Regional Search Endpoints**: Adzuna Developer API (`api.adzuna.com/v1/api/jobs/in/search/1`) for regional market tracking.
- **ATS Auto-Detection (`detect_ats`)**:
  When a candidate company is added, `jobsources.py` probes common public ATS namespaces (Ashby, Greenhouse, Lever, SmartRecruiters, Workable, Recruitee) using slug variations. If a valid public board responds, it is recorded in the configuration for polite API polling rather than web crawling.
- **Audit Logging**:
  Feed executions are tracked in SQLite:
  ```sql
  CREATE TABLE IF NOT EXISTS jobsources_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    items_count INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL
  );
  ```

### 2.3 Polite Crawler Core (`backend/src/sidequest/agents/crawl.py`)

The crawler engine functions as the single choke-point for all arbitrary outbound HTTP collection. It guarantees safety, politeness, and cache re-use across all agents via its core functions `fetch()`, `allowed()`, and `stats()`.

#### 1. Honest Identification
Every request transmits a transparent, truthful User-Agent string:
```text
User-Agent: Sidequest/0.3 (+https://github.com/ChadRabbit/sidequest; personal career research bot)
```
Sidequest never masquerades as Googlebot, Google Chrome, or Safari. The URL points to the open-source repository documenting its non-commercial purpose and engineering design.

#### 2. RFC 9309 `robots.txt` Compliance
- Before fetching any document from an unfamiliar host, `crawl.py` calls `_get_robots()` to retrieve and parse `http(s)://<host>/robots.txt`.
- Rules are parsed using Python's standard `urllib.robotparser.RobotFileParser` and cached in-memory and on disk for 24 hours.
- Respects `can_fetch("Sidequest", url)` or fallback `can_fetch("*", url)`.
- If robots.txt returns HTTP 404/4xx (Not Found), access is treated as allowed.
- If robots.txt returns HTTP 5xx (Server Error), the host is treated as disallowed for the remainder of the run to avoid burdening an unstable server.
- Parses and clamps `Crawl-delay` to a maximum ceiling (`MAX_CRAWL_DELAY_S = 60.0`).
- If an agent requests a disallowed URL, the engine halts immediately and raises `CrawlDisallowed`.

#### 3. Per-Host Rate Limiting & Jitter
- The crawler records per-host timing in the `host_state` table:
  ```sql
  CREATE TABLE IF NOT EXISTS host_state (
    host TEXT PRIMARY KEY,
    next_allowed_at REAL,
    fail_streak INTEGER DEFAULT 0,
    blocked_until REAL,
    last_challenge TEXT
  );
  ```
- Before issuing a network socket request, `crawl.py` checks `host_state.next_allowed_at`. If `now < next_allowed_at`, it sleeps until the timestamp is reached (clamped to `MAX_SLEEP_S = 120.0`).
- Following every request, it schedules the next permitted dispatch time:
  $$\text{next\_allowed\_at} = \text{now} + \text{min\_interval} + \text{jitter}$$
  Where `min_interval` defaults to 2.0s (customizable via `settings["crawl_min_interval"]`) and `jitter` is a pseudo-random floating interval between 0.0 and 0.5s (0–500ms).

#### 4. Caching & Conditional Requests (`304 Not Modified`)
- Responses are stored in the `http_cache` table:
  ```sql
  CREATE TABLE IF NOT EXISTS http_cache (
    url TEXT PRIMARY KEY,
    etag TEXT,
    last_modified TEXT,
    status INTEGER,
    body TEXT,
    content_type TEXT,
    fetched_at TEXT NOT NULL
  );
  ```
- **Freshness Cache**: If a URL was fetched within `max_age` (default 6 hours / 21,600s), the cached response body is served immediately with zero network I/O (`from_cache = 1`).
- **Conditional GET**: When the cache entry has expired, the crawler injects standard HTTP validation headers:
  - `If-None-Match: <etag>`
  - `If-Modified-Since: <last_modified>`
- **HTTP 304 Handling**: If the remote server returns `304 Not Modified`, the engine reuses the stored `body`, refreshes `fetched_at`, and records the request in `crawl_log` with `from_cache = 1`, transferring zero duplicate document payload over the wire.

#### 5. Backoff & Retry-After
- On HTTP `429 Too Many Requests` or `503 Service Unavailable`, `parse_retry_after()` parses the `Retry-After` header supporting both integer seconds and RFC 7231 / RFC 2822 HTTP-date formats.
- If `Retry-After` is absent, the engine computes exponential backoff with full jitter:
  $$\text{backoff} = \min(120, \text{base} \times 2^{\text{fail\_streak}} + \text{uniform}(0, 1))$$
  With `base = 2.0`s up to a maximum of 3 attempts before failure.

#### 6. Challenge Stop (Circuit Breaker)
- `is_challenge(status_code, body)` checks for defensive bot challenges:
  - HTTP status codes: persistent `401 Unauthorized`, `403 Forbidden`, or unresolvable `429`.
  - Signature string markers in the response body:
    - `"cf-chl"` (Cloudflare Challenge)
    - `"Just a moment"` (Cloudflare Waiting Room)
    - `"captcha"` (Generic CAPTCHA challenges)
    - `"verify you are human"` (Turnstile / Human verification gates)
    - `"px-captcha"` (PerimeterX)
    - `"datadome"` (DataDome interstitial)
- When a challenge signature is encountered:
  1. The host is immediately marked in `host_state` with `blocked_until = time.time() + 86400` (+24 hours).
  2. The triggering marker is saved in `host_state.last_challenge`.
  3. A diagnostic entry is committed to `crawl_log`:
     ```sql
     CREATE TABLE IF NOT EXISTS crawl_log (
       id INTEGER PRIMARY KEY,
       host TEXT NOT NULL,
       url TEXT NOT NULL,
       status INTEGER,
       from_cache INTEGER NOT NULL DEFAULT 0,
       ms INTEGER,
       note TEXT,
       at TEXT NOT NULL
     );
     ```
     with `note = 'challenge'`.
  4. The engine raises `Blocked`. Any subsequent attempt to query that host fails instantly at the gate without touching the network until the 24-hour lockout expires or an operator explicitly invokes the unblock endpoint (`/api/crawl/unblock/{host}` / `crawl.unblock(db, host)`).

### 2.4 DOM Extraction with `agent-browser`, Local Model & Self-Healing Recipes (`backend/src/sidequest/agents/domjobs.py`)

For company career destinations lacking an open JSON API or RSS feed, Sidequest integrates automated DOM extraction powered by the local CLI utility `agent-browser`:

- **Accessibility Snapshotting**:
  Instead of rendering noisy visual DOM trees, `domjobs.py` executes `agent-browser` in headless mode to capture semantic accessibility trees (`--dump-dom` / snapshot). This produces a clean, text-based structural representation of links, headings, and role landmarks.
- **Local Model Recipe Inference**:
  During the initial visit to an unknown career portal, Sidequest prompts a local LLM (`sidequest.llm.LLM`) to infer a deterministic site recipe modeled by `Recipe`:
  ```python
  class Recipe(BaseModel):
      role_names: list[str] = ["link"]
      link_prefix: str = ""
      title_pattern: str = ""
      next_label: str = ""
  ```
  The extracted recipe is persisted to SQLite:
  ```sql
  CREATE TABLE IF NOT EXISTS domjobs_recipes (
    host TEXT PRIMARY KEY,
    company TEXT,
    recipe_json TEXT NOT NULL,
    last_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
  );
  ```
- **Zero-LLM Fast Path & Self-Healing**:
  On subsequent runs, listings are extracted purely through deterministic selector matching using the stored recipe with zero LLM inference. Only if extraction validation fails (e.g., zero items matched after site DOM redesign) does the system invoke the local model to "heal" the recipe and update `domjobs_recipes`.
- **Pre-flight Circuit Breakers**:
  `domjobs.py` explicitly enforces `FORBIDDEN_HOSTS = {"linkedin.com", "naukri.com", "indeed.com"}` and scans snapshot contents for `CHALLENGE_MARKERS` prior to running recipes, immediately halting on bot challenges.

### 2.5 User's Playwright `career-site-scraper` Integration

Sidequest integrates with the user's external standalone Playwright project (`~/workplace/career-site-scraper`):

- **Decoupled Architecture**:
  The user's external scraper operates independently on a conservative schedule, walking targeted company career sites with full browser rendering and exporting job listings to disk.
- **Read-Only Ingestion Adapter (`agents/market.py`)**:
  Sidequest defines `latest_career_run(scraper_dir)` and `read_career_run(path)` to inspect the newest CSV/JSONL run artifact produced by `career-site-scraper`.
- **Pipeline Integration**:
  The function `collect_career_sites(db, settings, keywords)` ingests scraped listings into the unified `postings` table under `board = "career-site"`. This allows Sidequest to enrich its skill-gap models with real-world target company listings without running heavy, long-lived browser orchestration inside the primary backend process.

### 2.6 SSRF-Safe Fetcher (`backend/src/sidequest/net.py`)

All outbound HTTP calls originating from web feeds, config URLs, or LLM-suggested resources pass through the hardened network utility `safe_get()`:

```python
def safe_get(
    url: str,
    hops: int = 5,
    timeout: float = 20,
    headers: dict | None = None
) -> tuple[httpx.Response, str]:
    ...
```

- **Protocol Restrictions**: Only `http` and `https` schemes are permitted. File paths, cloud metadata endpoints (`http://169.254.169.254`), and local IPC schemes are rejected outright.
- **DNS CIDR Validation (`vetted_ip`)**:
  Before opening a socket, `net.py` resolves the target hostname via `socket.getaddrinfo()`. It verifies that every resolved IP address satisfies `ipaddress.ip_address(addr).is_global`. Any IP resolving to:
  - Loopback (`127.0.0.0/8`, `::1`)
  - Private networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`)
  - Carrier-grade NAT (`100.64.0.0/10`)
  - Link-local (`169.254.0.0/16`, `fe80::/10`)
  - Multicast and reserved blocks (`224.0.0.0/4`, `240.0.0.0/4`, `fc00::/7`)
  is blocked immediately with an `UnsafeURL` exception.
- **Pinned-IP Sockets (Anti-DNS Rebinding / TOCTOU Defense)**:
  To prevent Time-of-Check to Time-of-Use (TOCTOU) DNS rebinding attacks—where an attacker's DNS server responds with a legitimate public IP during validation but returns `127.0.0.1` upon socket connection—`_get_pinned()` binds the HTTP request directly to the vetted IP address. The original hostname is retained in the `Host` header and passed to `httpx` via `extensions={"sni_hostname": hostname}` to ensure accurate TLS SNI negotiation and certificate validation.
- **Redirect Re-validation**:
  `safe_get` disables automatic HTTP client redirection. Instead, it inspects redirect hops manually up to `hops = 5`, subjecting every subsequent `Location` header to full DNS validation and IP pinning.

### 2.7 Detection Lab (`backend/src/sidequest/agents/detectlab.py`)

The Detection Lab provides a local transparency harness to observe how automation tools and HTTP clients appear to modern bot-detection mechanisms. It does not probe remote third-party systems; instead, it runs locally or against controlled synthetic fixtures:

- **Signal Extraction (`BrowserChecks`)**:
  Measures standard client-side automation indicators:
  - `botd_bot` & `botd_kind`: Signals emitted by the open-source BotD inspection library (`@fingerprintjs/botd`).
  - `navigator.webdriver`: Standard W3C automation indicator.
  - `headless_ua`: Presence of headless patterns (`headless`, `phantomjs`, `slimerjs`) in the User-Agent.
  - `plugins_len`: Empty or missing browser plugin lists.
  - `languages`: System and browser language array configuration.
  - `webgl_vendor`: Detection of synthetic software renderers (e.g., SwiftShader, llvmpipe).
- **Header Auditing (`detectlab_headers`)**:
  Evaluates outbound HTTP request headers for missing or anomalous standard browser attributes, such as `Accept-Language` and client hints (`Sec-CH-UA`).
- **Transparency Reporting**:
  All findings are saved in `detectlab_reports` and `detectlab_headers`. By quantifying these signals in a local environment, Sidequest validates its polite-bot posture: Sidequest embraces its automated identity rather than attempting flawed, fragile evasion.

---

## 3. What We Deliberately Don't Do

To maintain technical clarity, network security, and compliance with ethical standards and website Terms of Service, Sidequest establishes three categorical operational boundaries:

### 1. No Fingerprint Spoofing
- Sidequest **never** alters or randomizes TLS client fingerprints. It does not employ JA3, JA4, or HTTP/2 frame spoofing to disguise its underlying networking stack (`httpx` or `curl`).
- It does **not** inject anti-detection stealth scripts or runtime shims into browser environments. It never tampers with `navigator.webdriver`, does not inject artificial noise into Canvas or WebGL contexts, does not mock audio buffers, and does not forge hardware concurrency values.
- It **never** routes requests through rotating residential proxy networks, bulletproof proxies, or VPN rotation swarms to mask source identity.
- It **never** forges consumer browser User-Agent strings. It unambiguously identifies itself as `Sidequest/0.3 (+https://github.com/ChadRabbit/sidequest; personal career research bot)`.

### 2. No CAPTCHA Solving
- Sidequest incorporates **zero** integrations with third-party CAPTCHA solving farms (e.g., 2Captcha, Anti-Captcha), vision-model automated clickers, or browser challenge bypassing services.
- The presentation of an interstitial challenge (such as Cloudflare Turnstile, PerimeterX, or DataDome) is treated by the architecture as an explicit, authoritative **revocation of consent** by the host.
- When any challenge page is encountered, Sidequest halts operations against that host immediately, records the challenge marker in `crawl_log`, enters a 24-hour circuit-breaker lockout (`blocked_until = now + 24h` in `host_state`), and raises `Blocked`. The system never attempts to bypass, click through, or re-request a challenge URL.

### 3. No LinkedIn, Naukri, or Indeed
- Sidequest strictly excludes closed-ecosystem, anti-bot-hardened commercial job portals—specifically `linkedin.com`, `naukri.com`, and `indeed.com`.
- These domains are explicitly codified in `FORBIDDEN_HOSTS` within the crawler and DOM extraction pipelines.
- Sidequest operates on the premise that career transition analysis does not require violating terms of service or attempting to harvest walled-garden user networks. Instead, it relies on open ATS boards (Greenhouse, Lever, Ashby), decentralized remote job feeds (Himalayas, Remotive, Jobicy), and the candidate's own curated direct employer target lists.

---

## 4. Verification and Diagnostics

The compliance and safety state of the crawler can be monitored directly via SQLite and the administrative API:

### Inspecting Crawl Telemetry
```bash
sqlite3 ~/.sidequest/sidequest.db "
SELECT host, status, from_cache, ms, note, at
FROM crawl_log
ORDER BY id DESC LIMIT 10;
"
```

### Checking Locked Circuit Breakers
```bash
sqlite3 ~/.sidequest/sidequest.db "
SELECT host, datetime(blocked_until, 'unixepoch') AS blocked_until, last_challenge
FROM host_state
WHERE blocked_until > strftime('%s', 'now');
"
```

### Manual Host Unblock
If a host was temporarily blocked during testing and needs administrative release prior to the 24-hour expiration:
```bash
curl -X POST http://127.0.0.1:8000/api/crawl/unblock/example.com
```

This updates `host_state` to reset `blocked_until = NULL`, `fail_streak = 0`, and `last_challenge = NULL`, restoring polite eligibility under standard `robots.txt` and rate-limiting constraints.
