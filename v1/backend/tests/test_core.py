import json
import subprocess

import pytest

from sidequest.agents import core, evidence, market
from sidequest.db import DB, now
from sidequest.llm import _first_json, strict_schema
from sidequest.schemas import TaskBrief


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _git_repo(path, commits=1):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    for i in range(commits):
        (path / f"f{i}.py").write_text("x = 1\n")
        subprocess.run(["git", "-C", str(path), "add", "."], check=True)
        subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-qm", f"c{i}"], check=True)


def _task(db, repo, checks, status="doing", started="2000-01-01T00:00:00+00:00"):
    tid = db.run("INSERT INTO tasks(title,kind,gap_skill,repo_path,done_checks,status,created_at,started_at)"
                 " VALUES(?,?,?,?,?,?,?,?)", "t", "project", "LLM evals", str(repo), json.dumps(checks), status, now(), started)
    t = db.one("SELECT * FROM tasks WHERE id=?", tid)
    t["done_checks"] = json.loads(t["done_checks"])
    return t


def test_strict_schema_closes_every_object():
    s = json.dumps(strict_schema(TaskBrief))
    assert '"additionalProperties": true' not in s
    assert s.count('"additionalProperties": false') >= 2  # TaskBrief + DoneCheck


def test_first_json_handles_fences_and_prose():
    assert json.loads(_first_json('sure!\n```json\n{"a": 1}\n```')) == {"a": 1}
    assert json.loads(_first_json('here {"a": {"b": 2}} done')) == {"a": {"b": 2}}


def test_verifier_passes_when_shipped(db, tmp_path):
    repo = tmp_path / "proj"
    _git_repo(repo)
    (repo / "README.md").write_text("hi")
    t = _task(db, repo, [{"kind": "commits_since_start", "target": "proj", "description": ""},
                         {"kind": "file_exists", "target": "README.md", "description": ""}])
    r = core.verify_task(db, t)
    assert r["passed"]
    assert db.one("SELECT status FROM tasks WHERE id=?", t["id"])["status"] == "verified"
    assert db.one("SELECT level FROM skills WHERE skill='LLM evals'")["level"] == "working"


def test_verifier_fails_without_new_commits(db, tmp_path):
    repo = tmp_path / "proj"
    _git_repo(repo)
    t = _task(db, repo, [{"kind": "commits_since_start", "target": "proj", "description": ""}],
              started="2999-01-01T00:00:00+00:00")  # future start: no commit counts
    assert not core.verify_task(db, t)["passed"]
    assert db.one("SELECT status FROM tasks WHERE id=?", t["id"])["status"] == "doing"


def test_verifier_refuses_commands_off_allowlist(db, tmp_path):
    repo = tmp_path / "proj"
    _git_repo(repo)
    t = _task(db, repo, [{"kind": "command_passes", "target": "rm -rf /", "description": ""}])
    r = core.verify_task(db, t)
    assert not r["passed"] and "allow-list" in r["checks"][0]["detail"]


def test_verifier_rejects_paths_outside_repo_and_private_urls(db, tmp_path):
    repo = tmp_path / "proj"
    _git_repo(repo)
    t = _task(db, repo, [{"kind": "file_exists", "target": "../../etc/passwd", "description": ""},
                         {"kind": "url_live", "target": "http://127.0.0.1:8765/api/state", "description": ""}])
    r = core.verify_task(db, t)
    assert not r["checks"][0]["passed"] and "outside" in r["checks"][0]["detail"]
    assert not r["checks"][1]["passed"] and "public" in r["checks"][1]["detail"]


def test_repo_name_is_sanitised():
    assert core.safe_repo_name("../../etc") == "etc"
    assert core.safe_repo_name("Eval Harness for RAG!") == "eval-harness-for-rag"
    assert core.safe_repo_name("...") == "sidequest-task"


def test_self_report_needs_explicit_yes(db, tmp_path):
    repo = tmp_path / "proj"
    t = _task(db, repo, [{"kind": "self_report", "target": "Did you write the post?", "description": ""}])
    assert not core.verify_task(db, t)["passed"]
    db.task_event(t["id"], "self_report_yes")
    t = db.one("SELECT * FROM tasks WHERE id=?", t["id"])
    t["done_checks"] = json.loads(t["done_checks"])
    assert core.verify_task(db, t)["passed"]


def test_demand_weights_must_over_nice(db):
    for i, skills in enumerate([{"must_have": ["Python", "LLM evals"], "nice_to_have": ["Go"]},
                                {"must_have": ["python"], "nice_to_have": ["LLM evals"]}]):
        db.run("INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
               f"p{i}", "x", "c", "FDE", json.dumps(skills), now())
    d, n = market.demand(db)
    d = dict(d)
    assert n == 2 and d["Python"] == 1.0 and d["LLM evals"] == 0.75 and d["Go"] == 0.25


def test_repo_digest_reads_recent_commits(tmp_path):
    repo = tmp_path / "r"
    _git_repo(repo, commits=2)
    digest = evidence.repo_digest(repo, days=7)
    assert "Python" in digest and "c1" in digest
    assert evidence.find_repos([str(tmp_path)]) == [repo]


def test_strict_schema_keeps_fields_named_title():
    s = strict_schema(TaskBrief)
    assert "title" in s["properties"] and "title" in s["required"]


def test_posting_salaries_reads_stated_ranges_only(db):
    rows = [{"must_have": [], "nice_to_have": [], "comp_low": 180000, "comp_high": 240000, "currency": "USD", "comp_period": "year"},
            {"must_have": [], "nice_to_have": [], "comp_low": 90, "comp_high": 110, "currency": "USD", "comp_period": "hour"},
            {"must_have": [], "nice_to_have": []}]
    for i, sk in enumerate(rows):
        db.run("INSERT INTO postings(id,board,company,title,skills,fetched_at) VALUES(?,?,?,?,?,?)",
               f"s{i}", "x", "c", "FDE", json.dumps(sk), now())
    out = market.posting_salaries(db)
    assert len(out) == 2
    assert {o["high"] for o in out} == {240000, 110 * 2080}
