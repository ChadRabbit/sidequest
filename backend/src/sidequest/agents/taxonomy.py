"""Skill taxonomy and normalisation agent.

Builds a canonical skill vocabulary for software / AI engineering / FDE.
Prevents fragmentation across different model outputs (e.g. 'LLM evals' vs
'LLM evaluation' vs 'Evaluating LLMs').
"""

from __future__ import annotations

import json
import math
import re
import struct
import urllib.parse
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from ..config import Settings
from ..db import DB, now
from ..net import safe_get

SCHEMA = """
CREATE TABLE IF NOT EXISTS skill_canon (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT UNIQUE NOT NULL,
  kind TEXT NOT NULL,
  esco_uri TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS skill_alias (
  alias TEXT PRIMARY KEY,
  canon_id INTEGER NOT NULL REFERENCES skill_canon(id),
  method TEXT NOT NULL,
  score REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS skill_vec (
  name TEXT PRIMARY KEY,
  vec BLOB NOT NULL,
  model TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS skill_pending (
  alias TEXT PRIMARY KEY,
  suggested_canon_id INTEGER NOT NULL REFERENCES skill_canon(id),
  score REAL NOT NULL,
  created_at TEXT NOT NULL
);
"""

EXEMPT_PLURALS = {
    "redis", "postgres", "postgresql", "express", "pandas", "nodejs", "nextjs",
    "vuejs", "reactjs", "rxjs", "prometheus", "kubernetes", "k8s", "aws", "gcp",
    "os", "linux", "devops", "mlops", "llmops", "gitops", "chaos", "spark",
    "physics", "analytics", "statistics", "metrics", "economics", "sales",
    "business", "status", "grass", "glass", "canvas", "cypress", "jboss", "keras"
}

ABBREVIATIONS = {
    "k8s": "kubernetes",
    "py": "python",
    "ts": "typescript",
    "js": "javascript",
    "golang": "go",
    "cpp": "c++",
    "csharp": "c#",
    "postgres": "postgresql",
    "pgsql": "postgresql",
    "fde": "forward deployed engineering",
    "ci/cd": "ci/cd",
    "cicd": "ci/cd",
    "tdd": "test-driven development",
    "sre": "reliability engineering",
    "ml": "machine learning",
    "nlp": "natural language processing",
    "genai": "generative ai",
    "gen-ai": "generative ai",
    "iac": "infrastructure as code",
    "llm": "llm",
    "rag": "rag",
    "mcp": "mcp",
}

# ~120 canonical skills for software / AI engineering / FDE
SEED_SKILLS: list[tuple[str, Literal["tech", "practice", "soft", "domain"], list[str]]] = [
    # --- Tech ---
    ("Python", "tech", ["py", "python3", "python 3", "python programming", "python scripting"]),
    ("SQL", "tech", ["relational databases", "sql queries", "ansi sql", "structured query language"]),
    ("TypeScript", "tech", ["ts", "typescript 5", "typescript3", "typescript lang"]),
    ("JavaScript", "tech", ["js", "ecmascript", "es6", "esnext", "vanilla js"]),
    ("Go", "tech", ["golang", "go programming", "go lang"]),
    ("Rust", "tech", ["rustlang", "rust programming", "rust lang"]),
    ("C++", "tech", ["cpp", "c/c++"]),
    ("C#", "tech", ["csharp", ".net", "dotnet", "c# .net"]),
    ("Java", "tech", ["jvm", "core java", "java 17", "java 21"]),
    ("Scala", "tech", ["scala programming"]),
    ("Bash", "tech", ["shell", "sh", "bash scripting", "shell scripting", "zsh"]),
    ("Docker", "tech", ["dockerfile", "containerization", "containers", "docker compose"]),
    ("Kubernetes", "tech", ["k8s", "k8s cluster", "k8s administration", "helm"]),
    ("AWS", "tech", ["amazon web services", "aws cloud", "amazon cloud", "ec2", "s3", "lambda"]),
    ("GCP", "tech", ["google cloud", "google cloud platform", "google cloud provider", "gcs", "bigquery"]),
    ("Azure", "tech", ["microsoft azure", "azure cloud"]),
    ("PostgreSQL", "tech", ["postgres", "pgsql", "postgres db", "postgresql database"]),
    ("MySQL", "tech", ["my-sql", "mysql database"]),
    ("Redis", "tech", ["redis cache", "redis key-value"]),
    ("MongoDB", "tech", ["mongo", "mongodb database"]),
    ("SQLite", "tech", ["sqlite3"]),
    ("Elasticsearch", "tech", ["elastic search", "opensearch", "elk stack"]),
    ("Kafka", "tech", ["apache kafka", "kafka streaming"]),
    ("RabbitMQ", "tech", ["rabbit-mq"]),
    ("PyTorch", "tech", ["torch", "pytorch framework"]),
    ("TensorFlow", "tech", ["tf", "tensorflow framework"]),
    ("JAX", "tech", ["google jax"]),
    ("Hugging Face", "tech", ["huggingface", "transformers", "hf hub", "hugging face transformers"]),
    ("LangChain", "tech", ["langchain framework"]),
    ("LlamaIndex", "tech", ["llama-index", "gpt index"]),
    ("FastAPI", "tech", ["fast-api", "fastapi framework"]),
    ("Flask", "tech", ["flask framework"]),
    ("Django", "tech", ["django framework"]),
    ("React", "tech", ["reactjs", "react.js", "react framework"]),
    ("Next.js", "tech", ["nextjs", "next.js"]),
    ("Vue", "tech", ["vuejs", "vue.js", "vue 3"]),
    ("Node.js", "tech", ["nodejs", "node"]),
    ("GraphQL", "tech", ["graphql api", "apollo graphql"]),
    ("REST APIs", "tech", ["rest", "restful", "rest api", "restful apis", "restful web services"]),
    ("gRPC", "tech", ["grpc services"]),
    ("Protocol Buffers", "tech", ["protobuf", "protobufs"]),
    ("Git", "tech", ["github", "gitlab", "git version control"]),
    ("Linux", "tech", ["unix", "linux administration", "ubuntu", "posix"]),
    ("Terraform", "tech", ["iac", "infrastructure as code", "terraform hcl"]),
    ("Ansible", "tech", ["ansible playbooks"]),
    ("Prometheus", "tech", ["prometheus monitoring"]),
    ("Grafana", "tech", ["grafana dashboards"]),
    ("Datadog", "tech", ["datadog apm"]),
    ("Snowflake", "tech", ["snowflake data warehouse"]),
    ("Databricks", "tech", ["databricks lakehouse"]),
    ("Apache Spark", "tech", ["spark", "pyspark", "spark sql"]),
    ("Trino", "tech", ["presto", "trino sql"]),
    ("dbt", "tech", ["data build tool"]),
    ("Airflow", "tech", ["apache airflow", "airflow dags"]),
    ("Vector Databases", "tech", ["vector db", "vector dbs", "pinecone", "weaviate", "chroma", "chromadb", "qdrant", "milvus"]),
    ("Ollama", "tech", ["ollama local"]),
    ("vLLM", "tech", ["vllm serving", "vllm inference"]),
    ("TensorRT-LLM", "tech", ["tensorrt", "trt-llm"]),
    ("ONNX", "tech", ["onnx runtime", "onnxruntime"]),
    ("OpenTelemetry", "tech", ["otel"]),
    ("WebSockets", "tech", ["websocket", "ws"]),
    ("Tailwind CSS", "tech", ["tailwind", "tailwindcss"]),
    ("Redux", "tech", ["redux toolkit", "rtk"]),
    ("Apache Flink", "tech", ["flink"]),
    ("ClickHouse", "tech", ["clickhouse db"]),
    ("Sentry", "tech", ["sentry error tracking"]),
    ("Nginx", "tech", ["nginx reverse proxy"]),

    # --- Practice ---
    ("RAG", "practice", ["retrieval augmented generation", "retrieval-augmented generation", "rag pipelines", "naive rag", "advanced rag"]),
    ("LLM evals", "practice", ["llm evaluation", "evaluating llms", "llm evaluation frameworks", "model evaluation", "eval pipelines", "eval harness", "evaluating llm", "llm evals framework"]),
    ("Agents", "practice", ["ai agents", "autonomous agents", "agentic workflows", "multi-agent systems", "agent frameworks", "agentic architecture"]),
    ("MCP", "practice", ["model context protocol", "mcp servers", "mcp tools"]),
    ("Prompt engineering", "practice", ["prompt design", "prompt optimization", "prompting", "few-shot prompting"]),
    ("Fine-tuning", "practice", ["lora", "qlora", "peft", "sft", "model fine-tuning", "fine tuning", "instruction tuning", "rlhf", "dpo"]),
    ("System design", "practice", ["software architecture", "distributed systems design", "systems architecture", "high level design", "hld"]),
    ("CI/CD", "practice", ["continuous integration", "continuous deployment", "cicd", "github actions", "gitlab ci"]),
    ("Test-driven development", "practice", ["tdd", "unit testing", "automated testing", "integration testing", "test automation"]),
    ("Code review", "practice", ["peer review", "pr review", "code quality"]),
    ("Microservices", "practice", ["microservice architecture", "distributed services", "service-oriented architecture", "soa"]),
    ("Event-driven architecture", "practice", ["event-driven", "event streaming", "pub/sub", "message queues"]),
    ("MLOps", "practice", ["machine learning operations", "ml ops", "model deployment", "model lifecycle management"]),
    ("LLMOps", "practice", ["llm ops", "llm deployment", "llm monitoring", "llm observability"]),
    ("Performance optimization", "practice", ["performance tuning", "profiling", "latency optimization", "query optimization"]),
    ("API design", "practice", ["api development", "interface design", "rest api design", "api contract"]),
    ("Data modeling", "practice", ["database design", "schema design", "entity relationship modeling"]),
    ("Security engineering", "practice", ["application security", "appsec", "cybersecurity", "infosec", "owasp", "auth"]),
    ("Reliability engineering", "practice", ["sre", "site reliability engineering", "high availability", "fault tolerance", "disaster recovery"]),
    ("Observability", "practice", ["monitoring and alerting", "telemetry", "logging", "metrics", "tracing", "distributed tracing"]),
    ("Agile methodologies", "practice", ["agile", "scrum", "kanban", "sprint planning"]),
    ("Forward deployed engineering", "practice", ["fde", "forward deployed", "deployment engineering", "field engineering", "customer deployment"]),
    ("Production debugging", "practice", ["incident response", "root cause analysis", "troubleshooting", "post-mortem"]),
    ("Technical documentation", "practice", ["api docs", "architecture docs", "writing documentation", "spec writing"]),
    ("Model quantization", "practice", ["quantization", "awq", "gptq", "gguf", "int8", "fp8"]),
    ("AI safety", "practice", ["alignment", "red teaming", "guardrails", "content moderation", "jailbreak prevention"]),
    ("Embeddings", "practice", ["text embeddings", "vector embeddings", "embedding models", "dense retrieval"]),
    ("Semantic search", "practice", ["vector search", "hybrid search", "neural search"]),
    ("Synthetic data generation", "practice", ["synthetic data", "data augmentation"]),

    # --- Soft ---
    ("Customer-facing communication", "soft", ["client communication", "customer interaction", "client-facing", "customer success"]),
    ("Stakeholder management", "soft", ["managing stakeholders", "executive communication", "partner management", "stakeholder alignment"]),
    ("Technical writing", "soft", ["tech writing", "documentation writing"]),
    ("Cross-functional collaboration", "soft", ["collaboration", "cross-team collaboration", "teamwork", "interpersonal skills"]),
    ("Problem solving", "soft", ["analytical thinking", "critical thinking", "complex problem solving"]),
    ("Mentorship", "soft", ["mentoring", "coaching", "technical leadership", "team leadership"]),
    ("Project management", "soft", ["delivery management", "project delivery", "task tracking"]),
    ("Presentation skills", "soft", ["public speaking", "demos", "tech talks", "pitching", "presentation"]),
    ("Requirements gathering", "soft", ["discovery", "scoping", "technical requirements", "client discovery"]),
    ("Negotiation", "soft", ["contract negotiation", "technical compromise", "trade-off negotiation"]),
    ("Adaptability", "soft", ["flexibility", "fast learner", "growth mindset"]),
    ("Prioritization", "soft", ["triage", "backlog grooming", "time management", "impact prioritization"]),
    ("Active listening", "soft", ["user interviews", "customer discovery"]),
    ("Conflict resolution", "soft", ["de-escalation", "consensus building"]),
    ("Customer empathy", "soft", ["user empathy", "client focus", "customer obsession"]),

    # --- Domain ---
    ("Natural language processing", "domain", ["nlp", "computational linguistics", "text processing"]),
    ("Computer vision", "domain", ["cv", "vision models", "image processing", "ocr"]),
    ("Information retrieval", "domain", ["ir", "search engines", "indexing"]),
    ("Recommendation systems", "domain", ["recommender systems", "recsys"]),
    ("Cloud computing", "domain", ["cloud infrastructure", "cloud platforms"]),
    ("Healthcare tech", "domain", ["healthtech", "digital health", "hipaa compliance"]),
    ("Fintech", "domain", ["financial technology", "payments", "pci-dss"]),
    ("Enterprise software", "domain", ["b2b saas", "enterprise b2b", "enterprise architecture"]),
    ("Developer tooling", "domain", ["devtools", "dev tools", "developer experience", "dx"]),
    ("E-commerce", "domain", ["ecommerce", "retail tech"]),
    ("Autonomous systems", "domain", ["robotics", "self-driving"]),
    ("Cyber security", "domain", ["threat intelligence"]),
    ("Big data", "domain", ["big data analytics", "data warehousing"]),
    ("Conversational AI", "domain", ["chatbots", "virtual assistants", "voice agents"]),
    ("Generative AI", "domain", ["genai", "generative models", "foundation models"]),
]


def ensure_schema(db: DB) -> None:
    """Ensure database schema is created and built-in seeds are loaded."""
    with db.conn() as c:
        c.executescript(SCHEMA)

    count_row = db.one("SELECT count(*) AS n FROM skill_canon")
    if count_row and count_row["n"] > 0:
        return

    # Seed canonical skills and their initial aliases
    t = now()
    for name, kind, aliases in SEED_SKILLS:
        canon_id = db.run(
            "INSERT INTO skill_canon(name, kind, created_at) VALUES(?,?,?)",
            name, kind, t,
        )
        # Exact alias (lowercase)
        db.run(
            "INSERT OR IGNORE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)",
            name.lower(), canon_id, "exact", 1.0,
        )
        # Rule-normalized canon name
        norm_canon = normalise_rule(name)
        if norm_canon:
            db.run(
                "INSERT OR IGNORE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)",
                norm_canon, canon_id, "rule", 1.0,
            )
        # Known aliases
        for alias in aliases:
            a_low = alias.lower().strip()
            if a_low:
                db.run(
                    "INSERT OR IGNORE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)",
                    a_low, canon_id, "rule", 1.0,
                )
                a_norm = normalise_rule(a_low)
                if a_norm and a_norm != a_low:
                    db.run(
                        "INSERT OR IGNORE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)",
                        a_norm, canon_id, "rule", 1.0,
                    )


def singularise_word(w: str) -> str:
    """Singularise a single word using lightweight English morphological rules."""
    if w in EXEMPT_PLURALS or w.endswith((".js", ".ts")):
        return w
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("sses") and len(w) > 4:
        return w[:-2]
    if w.endswith(("ches", "shes", "xes", "zes")) and len(w) > 4:
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


def normalise_rule(name: str) -> str:
    """Apply rule normalisation: lowercase, strip punctuation, strip version numbers,

    singularise simple plurals, and expand common abbreviations.
    """
    s = name.strip().lower()
    if not s:
        return ""

    # Check full phrase abbreviation
    if s in ABBREVIATIONS:
        s = ABBREVIATIONS[s]

    # Strip version numbers (e.g. 'python 3.12', 'python3', 'vue 3', 'v2.0')
    s = re.sub(r"\b(python|vue|angular|react|oauth|html|css|ecmascript|java|typescript)\s*(\d+(?:\.\d+)*\+?)\b", r"\1", s)
    s = re.sub(r"\b(v|ver|version)\s*\d+(?:\.\d+)*\+?\b", "", s)
    s = re.sub(r"(?<=[a-zA-Z\s])\s+\d+(?:\.\d+)*\+?\b", "", s)

    # Strip punctuation, preserving tech symbols (+, #, ., -, /)
    s = re.sub(r"[(),:;!?\"'*\[\]{}_@%&~`=<>|\\]", " ", s)

    # Token-based abbreviation expansion and singularisation
    tokens = s.split()
    norm_tokens: list[str] = []
    for token in tokens:
        if token in (".net",):
            t = token
        else:
            t = token.strip(".,-")
        if not t:
            continue
        if t in ABBREVIATIONS:
            t = ABBREVIATIONS[t]
        t = singularise_word(t)
        norm_tokens.append(t)

    res = " ".join(norm_tokens)
    if res in ABBREVIATIONS:
        res = ABBREVIATIONS[res]
    return res


def serialize_vec(vec: list[float]) -> bytes:
    """Pack float32 vector into bytes."""
    return struct.pack(f"{len(vec)}f", *vec)


def deserialize_vec(blob: bytes) -> list[float]:
    """Unpack bytes into list of float32."""
    return list(struct.unpack(f"{len(blob) // 4}f", blob))


def cosine_sim(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two float vectors using numpy or pure Python."""
    if not a or not b or len(a) != len(b):
        return 0.0
    try:
        import numpy as np
        va = np.asarray(a, dtype=np.float32)
        vb = np.asarray(b, dtype=np.float32)
        norm_a = float(np.linalg.norm(va))
        norm_b = float(np.linalg.norm(vb))
        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0
        return float(np.dot(va, vb) / (norm_a * norm_b))
    except ImportError:
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(y * y for y in b))
        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0
        return dot / (norm_a * norm_b)


def embed_text(text: str, settings: Settings | None = None) -> list[float] | None:
    """Fetch embedding vector via local Ollama. Returns None if Ollama or model is unavailable."""
    if settings is None:
        return None
    url = settings["ollama_url"] or "http://127.0.0.1:11434"
    model = settings["embed_model"] or "nomic-embed-text"
    endpoint = f"{url.rstrip('/')}/api/embed"
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(endpoint, json={"model": model, "input": text})
            if resp.status_code == 200:
                data = resp.json()
                if "embeddings" in data and data["embeddings"]:
                    return [float(x) for x in data["embeddings"][0]]
                if "embedding" in data and data["embedding"]:
                    return [float(x) for x in data["embedding"]]
            # Fallback for older Ollama /api/embeddings endpoint
            if resp.status_code == 404:
                resp2 = client.post(f"{url.rstrip('/')}/api/embeddings", json={"model": model, "prompt": text})
                if resp2.status_code == 200:
                    data2 = resp2.json()
                    if "embedding" in data2:
                        return [float(x) for x in data2["embedding"]]
    except Exception:
        return None
    return None


def get_vec(db: DB, name: str) -> list[float] | None:
    """Retrieve cached vector from skill_vec."""
    row = db.one("SELECT vec FROM skill_vec WHERE name = ?", name)
    if row and row["vec"]:
        return deserialize_vec(row["vec"])
    return None


def save_vec(db: DB, name: str, vec: list[float], model: str) -> None:
    """Cache vector in skill_vec."""
    blob = serialize_vec(vec)
    db.run("INSERT OR REPLACE INTO skill_vec(name, vec, model) VALUES(?,?,?)", name, blob, model)


def esco_lookup(name: str) -> tuple[str, str] | None:
    """Lookup concept in European Skills/Competences (ESCO) API using safe_get."""
    url = f"https://ec.europa.eu/esco/api/search?text={urllib.parse.quote(name)}&type=skill&language=en&limit=1"
    try:
        resp, _ = safe_get(url, timeout=10.0)
        if resp.status_code == 200:
            data = resp.json()
            results = (data.get("_embedded") or {}).get("results") or []
            if results:
                top = results[0]
                return top.get("title", ""), top.get("uri", "")
    except Exception:
        return None
    return None


def _clean_canon_name(s: str) -> str:
    """Format raw skill name for canonical entry."""
    stripped = s.strip()
    if any(c.isupper() for c in stripped):
        return stripped
    return stripped.title()


def _try_attach_esco(db: DB, canon_id: int, canon_name: str) -> None:
    esco_res = esco_lookup(canon_name)
    if esco_res:
        esco_title, esco_uri = esco_res
        if normalise_rule(esco_title) == normalise_rule(canon_name):
            db.run("UPDATE skill_canon SET esco_uri=? WHERE id=?", esco_uri, canon_id)


def canonical(db: DB, name: str, settings: Settings | None = None) -> str:
    """Resolve a skill name to its canonical vocabulary entry.

    Chain:
    1. Exact alias lookup (pure Python / SQLite fast path)
    2. Exact canon name lookup
    3. Rule normalisation lookup
    4. Optional ESCO lookup (if settings['taxonomy_esco'])
    5. Embedding nearest canon:
       cos >= 0.86 -> alias it to nearest canon
       0.78 <= cos < 0.86 -> record in pending list, then create new canon
    6. Else -> create a new canon
    """
    raw = name.strip()
    if not raw:
        return ""
    low = raw.lower()

    # 1. Exact alias fast path (pure SQL/Python)
    row = db.one(
        "SELECT c.id, c.name, c.esco_uri FROM skill_alias a JOIN skill_canon c ON a.canon_id = c.id WHERE a.alias = ?",
        low,
    )
    if row:
        if settings is not None and settings["taxonomy_esco"] and not row["esco_uri"]:
            _try_attach_esco(db, row["id"], row["name"])
        return row["name"]

    # 2. Exact match in skill_canon
    row = db.one("SELECT id, name, esco_uri FROM skill_canon WHERE LOWER(name) = ?", low)
    if row:
        db.run("INSERT OR IGNORE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)", low, row["id"], "exact", 1.0)
        if settings is not None and settings["taxonomy_esco"] and not row["esco_uri"]:
            _try_attach_esco(db, row["id"], row["name"])
        return row["name"]

    # 3. Rule normalisation
    norm = normalise_rule(low)
    if norm:
        row = db.one("SELECT c.name, c.id, c.esco_uri FROM skill_alias a JOIN skill_canon c ON a.canon_id = c.id WHERE a.alias = ?", norm)
        if row:
            db.run("INSERT OR IGNORE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)", low, row["id"], "rule", 1.0)
            if settings is not None and settings["taxonomy_esco"] and not row["esco_uri"]:
                _try_attach_esco(db, row["id"], row["name"])
            return row["name"]

        row = db.one("SELECT id, name, esco_uri FROM skill_canon WHERE LOWER(name) = ?", norm)
        if row:
            db.run("INSERT OR IGNORE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)", low, row["id"], "rule", 1.0)
            if settings is not None and settings["taxonomy_esco"] and not row["esco_uri"]:
                _try_attach_esco(db, row["id"], row["name"])
            return row["name"]

    # 4. Optional ESCO lookup if enabled
    esco_uri = None
    if settings is not None and settings["taxonomy_esco"]:
        esco_res = esco_lookup(raw)
        if esco_res:
            esco_title, esco_link = esco_res
            if normalise_rule(esco_title) == (norm or low):
                esco_uri = esco_link
                row = db.one("SELECT id, name FROM skill_canon WHERE LOWER(name) = ?", esco_title.lower())
                if row:
                    db.run("UPDATE skill_canon SET esco_uri=? WHERE id=?", esco_uri, row["id"])
                    db.run("INSERT OR IGNORE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)", low, row["id"], "esco", 1.0)
                    return row["name"]

    # 5. Embedding nearest canon
    embed_model = (settings["embed_model"] if settings else None) or "nomic-embed-text"
    v_cand = get_vec(db, norm or low)
    if v_cand is None and settings is not None:
        v_cand = embed_text(norm or low, settings)
        if v_cand is not None:
            save_vec(db, norm or low, v_cand, embed_model)

    if v_cand is not None:
        canons = db.all("SELECT id, name FROM skill_canon")
        best_canon = None
        max_sim = -1.0
        for c in canons:
            v_c = get_vec(db, c["name"].lower())
            if v_c is None and settings is not None:
                v_c = embed_text(c["name"], settings)
                if v_c is not None:
                    save_vec(db, c["name"].lower(), v_c, embed_model)
            if v_c is not None:
                sim = cosine_sim(v_cand, v_c)
                if sim > max_sim:
                    max_sim = sim
                    best_canon = c

        if best_canon is not None:
            if max_sim >= 0.86:
                db.run(
                    "INSERT OR REPLACE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)",
                    low, best_canon["id"], "embedding", max_sim,
                )
                db.run("DELETE FROM skill_pending WHERE alias = ?", low)
                return best_canon["name"]
            if 0.78 <= max_sim < 0.86:
                db.run(
                    "INSERT OR REPLACE INTO skill_pending(alias, suggested_canon_id, score, created_at) VALUES(?,?,?,?)",
                    low, best_canon["id"], max_sim, now(),
                )
                # falls through to create a new canon

    # 6. Else create a new canon
    canon_name = _clean_canon_name(raw)
    row = db.one("SELECT id, name FROM skill_canon WHERE LOWER(name) = ?", canon_name.lower())
    if row:
        cid = row["id"]
        cname = row["name"]
    else:
        cid = db.run(
            "INSERT INTO skill_canon(name, kind, esco_uri, created_at) VALUES(?,?,?,?)",
            canon_name, "tech", esco_uri, now(),
        )
        cname = canon_name

    db.run(
        "INSERT OR REPLACE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)",
        low, cid, "exact", 1.0,
    )
    if v_cand is not None:
        save_vec(db, cname.lower(), v_cand, embed_model)

    return cname


def merge_skills(db: DB, alias: str, canon: str) -> dict[str, Any]:
    """Merge an alias (or existing tentative canon) into a target canonical skill."""
    alias_raw = alias.strip()
    canon_raw = canon.strip()
    if not alias_raw or not canon_raw:
        raise ValueError("alias and canon must not be empty")

    alias_low = alias_raw.lower()
    canon_low = canon_raw.lower()

    row = db.one("SELECT id, name FROM skill_canon WHERE LOWER(name) = ?", canon_low)
    if row:
        canon_id = row["id"]
        canon_name = row["name"]
    else:
        canon_name = _clean_canon_name(canon_raw)
        canon_id = db.run("INSERT INTO skill_canon(name, kind, created_at) VALUES(?,?,?)", canon_name, "tech", now())

    # If the alias was also registered as a canon, re-link its aliases and delete it
    old_canon = db.one("SELECT id FROM skill_canon WHERE LOWER(name) = ?", alias_low)
    if old_canon and old_canon["id"] != canon_id:
        old_id = old_canon["id"]
        db.run("UPDATE skill_alias SET canon_id=? WHERE canon_id=?", canon_id, old_id)
        db.run("UPDATE skill_pending SET suggested_canon_id=? WHERE suggested_canon_id=?", canon_id, old_id)
        db.run("DELETE FROM skill_canon WHERE id=?", old_id)

    db.run(
        "INSERT OR REPLACE INTO skill_alias(alias, canon_id, method, score) VALUES(?,?,?,?)",
        alias_low, canon_id, "exact", 1.0,
    )
    db.run("DELETE FROM skill_pending WHERE alias = ?", alias_low)

    return {"ok": True, "alias": alias_low, "canon": canon_name}


def list_canons(db: DB, kind: str | None = None) -> list[dict]:
    """List canonical skills, optionally filtered by kind."""
    if kind:
        return db.all("SELECT id, name, kind, esco_uri, created_at FROM skill_canon WHERE kind=? ORDER BY name", kind)
    return db.all("SELECT id, name, kind, esco_uri, created_at FROM skill_canon ORDER BY name")


def list_pending(db: DB) -> list[dict]:
    """List pending alias suggestions awaiting review."""
    return db.all(
        "SELECT p.alias, p.suggested_canon_id, c.name AS suggested_canon, p.score, p.created_at "
        "FROM skill_pending p JOIN skill_canon c ON p.suggested_canon_id = c.id "
        "ORDER BY p.score DESC, p.created_at DESC"
    )


class MappingReport(dict):
    """Dictionary mapping raw_skill -> canonical_skill with metadata compatibility."""

    def __init__(self, mapping: dict[str, str], **kwargs: Any) -> None:
        super().__init__(mapping)
        self["mapping"] = mapping
        for k, v in kwargs.items():
            self[k] = v

    def __getitem__(self, key: str) -> Any:
        if key in self:
            return super().__getitem__(key)
        mapping = self.get("mapping", {})
        if key in mapping:
            return mapping[key]
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        if key in self:
            return super().get(key, default)
        return self.get("mapping", {}).get(key, default)


def normalise_all(db: DB, settings: Settings | None = None) -> MappingReport:
    """Canonicalise every skill name in postings.skills (must_have/nice_to_have),

    skills.skill and gaps.skill, and return a mapping report.
    Crucial: MUST NOT rewrite the raw postings json.
    """
    postings_raw: list[str] = []
    for row in db.all("SELECT skills FROM postings WHERE skills IS NOT NULL"):
        try:
            sk = json.loads(row["skills"]) if isinstance(row["skills"], str) else row["skills"]
            if isinstance(sk, dict):
                for item in sk.get("must_have", []) or []:
                    if isinstance(item, str) and item.strip():
                        postings_raw.append(item.strip())
                for item in sk.get("nice_to_have", []) or []:
                    if isinstance(item, str) and item.strip():
                        postings_raw.append(item.strip())
        except Exception:
            continue

    user_skills = [r["skill"].strip() for r in db.all("SELECT skill FROM skills") if r.get("skill")]
    gaps_skills = [r["skill"].strip() for r in db.all("SELECT skill FROM gaps") if r.get("skill")]

    all_raw = sorted(set(postings_raw) | set(user_skills) | set(gaps_skills))
    mapping: dict[str, str] = {}
    for raw in all_raw:
        mapping[raw] = canonical(db, raw, settings)

    return MappingReport(
        mapping=mapping,
        total_skills=len(all_raw),
        unique_canonical=len(set(mapping.values())),
        postings_skills_count=len(postings_raw),
        user_skills_count=len(user_skills),
        gaps_skills_count=len(gaps_skills),
    )


def run(db: DB, settings: Settings) -> str:
    """Daily pipeline stage: normalise all skills and return a one-line summary."""
    ensure_schema(db)
    report = normalise_all(db, settings)
    pending = db.all("SELECT alias FROM skill_pending")
    total_canon = db.one("SELECT count(*) AS n FROM skill_canon")
    n_canon = total_canon["n"] if total_canon else 0
    return f"taxonomy: {len(report.get('mapping', {}))} skills mapped to {n_canon} canonical ({len(pending)} pending review)"
