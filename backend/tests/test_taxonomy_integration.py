import json
import pytest

from sidequest.agents import core, market, taxonomy
from sidequest.db import DB, now
from sidequest.schemas import Gaps


class FakeLLM:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.prompts = []

    def structured(self, system, prompt, schema, effort="medium"):
        self.prompts.append(prompt)
        item = self.outputs.pop(0)
        if isinstance(item, schema):
            return item
        return schema.model_validate(item)

    def chat(self, system, messages, effort="medium"):
        return "ok"


@pytest.fixture
def db(tmp_path):
    d = DB(tmp_path / "t.db")
    taxonomy.ensure_schema(d)
    return d


def test_market_demand_canonical_aggregation(db):
    """Test market.demand() canonical aggregation and deduplication."""
    # Posting 1: must_have contains two synonyms ("k8s" and "Kubernetes") plus "Docker"
    # Posting 2: must_have contains "k8s", nice_to_have contains "docker compose"
    # Posting 3: must_have contains "Python", nice_to_have contains synonym "py"
    db.run(
        "INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
        "p1", "greenhouse", "CompanyA", "FDE",
        json.dumps({"must_have": ["k8s", "Kubernetes"], "nice_to_have": ["Docker"]}),
        now(),
    )
    db.run(
        "INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
        "p2", "lever", "CompanyB", "AI Eng",
        json.dumps({"must_have": ["k8s"], "nice_to_have": ["docker compose"]}),
        now(),
    )
    db.run(
        "INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
        "p3", "ashby", "CompanyC", "Platform Eng",
        json.dumps({"must_have": ["Python"], "nice_to_have": ["py"]}),
        now(),
    )

    d, n = market.demand(db)
    assert n == 3
    d_dict = dict(d)

    # Canonical skill key "Kubernetes" appears across postings (p1 and p2)
    # In p1, "k8s" and "Kubernetes" count as 1.0 (no double count)
    # In p2, "k8s" counts as 1.0
    # Combined share: (1.0 + 1.0) / 3 = 0.667
    assert "Kubernetes" in d_dict
    assert d_dict["Kubernetes"] == round(2.0 / 3, 3)
    assert "k8s" not in d_dict

    # "Docker" in p1 (nice_to_have 0.5) and "docker compose" in p2 (nice_to_have 0.5)
    # Both canonicalize to "Docker". Combined share: (0.5 + 0.5) / 3 = 0.333
    assert "Docker" in d_dict
    assert d_dict["Docker"] == round(1.0 / 3, 3)
    assert "docker compose" not in d_dict

    # "Python" in p3 has must_have ["Python"] and nice_to_have ["py"].
    # Synonym in nice_to_have must not double count against must_have.
    assert "Python" in d_dict
    assert d_dict["Python"] == round(1.0 / 3, 3)
    assert "py" not in d_dict


def test_market_cert_demand_canonical_aggregation(db):
    """Test market.cert_demand() canonical aggregation."""
    # Seed an alias for a certification in taxonomy
    taxonomy.merge_skills(db, "aws certified solutions architect", "AWS Solutions Architect")
    taxonomy.merge_skills(db, "aws csa", "AWS Solutions Architect")

    # Posting 1 contains two variants in the same posting
    db.run(
        "INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
        "c1", "greenhouse", "CompanyA", "Cloud Eng",
        json.dumps({"certifications": ["aws csa", "AWS Certified Solutions Architect"]}),
        now(),
    )
    # Posting 2 contains one variant
    db.run(
        "INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
        "c2", "lever", "CompanyB", "Solutions Architect",
        json.dumps({"certifications": ["aws csa"]}),
        now(),
    )
    # Posting 3 contains a different certification
    db.run(
        "INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
        "c3", "ashby", "CompanyC", "K8s Eng",
        json.dumps({"certifications": ["CKA"]}),
        now(),
    )

    certs = market.cert_demand(db)
    c_dict = dict(certs)

    # c1 deduplicates synonyms to 1; c2 adds 1. Total = 2.
    assert "AWS Solutions Architect" in c_dict
    assert c_dict["AWS Solutions Architect"] == 2
    assert "aws csa" not in c_dict
    assert "aws certified solutions architect" not in c_dict
    assert c_dict.get("CKA") == 1


def test_per_call_cache_behavior(db, monkeypatch):
    """Test that canonical is called at most once per unique input within a call,

    and called again on separate invocations.
    """
    call_counts: dict[str, int] = {}
    orig_canonical = taxonomy.canonical

    def counting_canonical(d, name, settings=None):
        call_counts[name] = call_counts.get(name, 0) + 1
        return orig_canonical(d, name, settings)

    monkeypatch.setattr(taxonomy, "canonical", counting_canonical)

    # 1. demand() caching test
    for i in range(3):
        db.run(
            "INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
            f"cache-post-{i}", "b", "c", "t",
            json.dumps({"must_have": ["Python", "SQL"], "nice_to_have": ["Python"]}),
            now(),
        )

    call_counts.clear()
    market.demand(db)
    # "Python" and "SQL" appear repeatedly, but should each invoke canonical at most once
    assert call_counts.get("Python", 0) <= 1
    assert call_counts.get("SQL", 0) <= 1
    assert call_counts.get("Python", 0) + call_counts.get("SQL", 0) >= 2
    first_demand_calls = dict(call_counts)

    # A separate invocation of demand() must create a fresh cache and invoke canonical again
    call_counts.clear()
    market.demand(db)
    assert call_counts.get("Python", 0) <= 1
    assert call_counts.get("SQL", 0) <= 1
    assert call_counts == first_demand_calls

    # 2. cert_demand() caching test
    for i in range(3):
        db.run(
            "INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
            f"cache-cert-{i}", "b", "c", "t",
            json.dumps({"certifications": ["CKA", "CKA"]}),
            now(),
        )

    call_counts.clear()
    market.cert_demand(db)
    assert call_counts.get("CKA", 0) <= 1
    first_cert_calls = dict(call_counts)

    # Separate invocation of cert_demand()
    call_counts.clear()
    market.cert_demand(db)
    assert call_counts.get("CKA", 0) <= 1
    assert call_counts == first_cert_calls

    # 3. assess_gaps() caching test
    db.run("DELETE FROM skills")
    db.run("INSERT INTO skills(skill,level,evidence,source_ref,updated_at) VALUES(?,?,?,?,?)",
           "Python", "working", "ev", "test", now())
    db.run("INSERT INTO skills(skill,level,evidence,source_ref,updated_at) VALUES(?,?,?,?,?)",
           "py", "exposure", "ev", "test", now())

    fake_gaps = {
        "gaps": [
            {"skill": "Python", "demand": 0.9, "have": "working", "priority": 0.8, "why": "Need it"},
        ]
    }

    call_counts.clear()
    llm1 = FakeLLM([fake_gaps])
    core.assess_gaps(db, llm1, [("Python", 0.9), ("Python", 0.9)], 2)
    assert call_counts.get("Python", 0) <= 1
    first_gaps_calls = dict(call_counts)

    call_counts.clear()
    llm2 = FakeLLM([fake_gaps])
    core.assess_gaps(db, llm2, [("Python", 0.9), ("Python", 0.9)], 2)
    assert call_counts.get("Python", 0) <= 1
    assert call_counts == first_gaps_calls


def test_error_fallback(db, monkeypatch):
    """Test that runtime errors in taxonomy.canonical fall back to raw names."""
    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(taxonomy, "canonical", boom)

    db.run(
        "INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
        "err-p1", "greenhouse", "Acme", "Dev",
        json.dumps({
            "must_have": ["CustomSkillOne"],
            "nice_to_have": ["CustomSkillTwo"],
            "certifications": ["CustomCertX"],
        }),
        now(),
    )

    # demand() succeeds and falls back cleanly
    d, n = market.demand(db)
    assert n >= 1
    d_dict = dict(d)
    assert "CustomSkillOne" in d_dict or "customskillone" in {k.lower() for k in d_dict}

    # cert_demand() succeeds and falls back cleanly
    c = market.cert_demand(db)
    c_dict = dict(c)
    assert "CustomCertX" in c_dict or "customcertx" in {k.lower() for k in c_dict}

    # assess_gaps() succeeds and falls back cleanly
    fake_gaps = {
        "gaps": [
            {"skill": "CustomSkillOne", "demand": 0.8, "have": "working", "priority": 0.5, "why": "Fallback works"},
        ]
    }
    llm = FakeLLM([fake_gaps])
    gaps = core.assess_gaps(db, llm, [("CustomSkillOne", 0.8)], 1)
    assert len(gaps) == 1
    assert gaps[0]["skill"] == "CustomSkillOne"


def test_core_assess_gaps_canonical_matching_and_level_merging(db):
    """Test that assess_gaps matches aliases and merges to highest proficiency level."""
    # Seed skills with alias rows: "py" at "exposure", "python3" at "strong"
    db.run("DELETE FROM skills")
    db.run("DELETE FROM gaps")
    db.run(
        "INSERT INTO skills(skill,level,evidence,source_ref,updated_at) VALUES(?,?,?,?,?)",
        "py", "exposure", "Tutorials only", "onboarding", now(),
    )
    db.run(
        "INSERT INTO skills(skill,level,evidence,source_ref,updated_at) VALUES(?,?,?,?,?)",
        "python3", "strong", "Wrote large production systems", "onboarding", now(),
    )
    # Also add k8s at working
    db.run(
        "INSERT INTO skills(skill,level,evidence,source_ref,updated_at) VALUES(?,?,?,?,?)",
        "k8s", "working", "Managed clusters", "onboarding", now(),
    )

    # Postings demanding Python and Kubernetes
    db.run(
        "INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
        "p-assess-1", "b", "c", "FDE",
        json.dumps({"must_have": ["Python", "Kubernetes"], "nice_to_have": []}),
        now(),
    )
    demand, n = market.demand(db)

    # The LLM returns gaps for Python and Kubernetes (even if LLM reported have as "exposure" or "none")
    fake_gaps = {
        "gaps": [
            {"skill": "Python", "demand": 1.0, "have": "exposure", "priority": 0.9, "why": "Need Python"},
            {"skill": "Kubernetes", "demand": 0.8, "have": "none", "priority": 0.7, "why": "Need K8s"},
        ]
    }
    llm = FakeLLM([fake_gaps])
    gaps = core.assess_gaps(db, llm, demand, n)

    # Verify gaps table in database
    row_py = db.one("SELECT * FROM gaps WHERE skill='Python'")
    assert row_py is not None
    # User's highest level between "exposure" (py) and "strong" (python3) is "strong"
    assert row_py["have"] == "strong"

    row_k8s = db.one("SELECT * FROM gaps WHERE skill='Kubernetes'")
    assert row_k8s is not None
    # User had "k8s" at "working" -> matches canonical "Kubernetes"
    assert row_k8s["have"] == "working"

    # Also verify returned gap list
    g_map = {g["skill"]: g for g in gaps}
    assert g_map["Python"]["have"] == "strong"
    assert g_map["Kubernetes"]["have"] == "working"
