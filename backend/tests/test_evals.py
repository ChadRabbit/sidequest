import json
import subprocess
import sys

import pytest

from sidequest import evals
from sidequest.db import DB, now
from sidequest.evals import extraction, planner, stability


class FakeLLM:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.prompts = []

    def structured(self, system, prompt, schema, effort="medium"):
        self.prompts.append(prompt)
        return schema.model_validate(self.outputs.pop(0))

    def chat(self, system, messages, effort="medium"):
        return "ok"


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


# ---------------------------------------------------------------- extraction

def test_normalise_synonyms_and_punctuation():
    assert extraction.normalise("LLMs") == "llm"
    assert extraction.normalise("Python3") == "python"
    assert extraction.normalise("K8s") == "kubernetes"
    assert extraction.normalise("Evals") == "llm evals"
    assert extraction.normalise("  FastAPI. ") == "fastapi"
    assert extraction.normalise("C++") == "c++"
    assert extraction.normalise("C#") == "c#"
    assert extraction.normalise("large language models") == "llm"
    assert extraction.normalise("JS") == "javascript"
    assert extraction.normalise("TS") == "typescript"
    assert extraction.normalise(None) == ""


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_score_known_prf(tmp_path):
    path = tmp_path / "data" / "labels.jsonl"
    _write(path, [
        {"id": "a", "model": {"must_have": ["Python3", "LLMs", "Docker"], "nice_to_have": ["k8s"]},
         "gold": {"must_have": ["python", "llm", "SQL"], "nice_to_have": ["Kubernetes"]}},
        {"id": "b", "model": {"must_have": ["Evals"], "nice_to_have": []},
         "gold": {"must_have": ["LLM evals", "RAG"], "nice_to_have": []}},
        {"id": "c", "model": {"must_have": ["Go"], "nice_to_have": []}, "gold": None},  # unlabelled: ignored
    ])
    s = extraction.score(path)
    assert s["labelled"] == 2
    # must_have: tp = python, llm, llm evals = 3; fp = docker = 1; fn = sql, rag = 2
    mh = s["must_have"]
    assert (mh["tp"], mh["fp"], mh["fn"]) == (3, 1, 2)
    assert mh["precision"] == 0.75 and mh["recall"] == 0.6
    assert mh["f1"] == pytest.approx(2 * 0.75 * 0.6 / 1.35, abs=1e-4)
    # all: kubernetes adds one tp
    al = s["all"]
    assert (al["tp"], al["fp"], al["fn"]) == (4, 1, 2)
    assert dict(s["false_positives"]) == {"docker": 1}
    assert dict(s["false_negatives"]) == {"sql": 1, "rag": 1}


def test_score_zero_labels(tmp_path):
    assert extraction.score(tmp_path / "missing.jsonl") == {"labelled": 0}
    path = tmp_path / "x.jsonl"
    _write(path, [{"id": "a", "model": {"must_have": ["x"]}, "gold": None}])
    assert extraction.score(path) == {"labelled": 0}
    # empty file or directory
    empty_file = tmp_path / "empty.jsonl"
    empty_file.write_text("", encoding="utf-8")
    assert extraction.score(empty_file) == {"labelled": 0}
    assert extraction.score(tmp_path) == {"labelled": 0}


def test_export_stratified_by_board(db, tmp_path):
    skills = json.dumps({"must_have": ["Python"], "nice_to_have": []})
    for i in range(10):
        db.run("INSERT INTO postings(id,board,company,title,text,skills,fetched_at) VALUES(?,?,?,?,?,?,?)",
               f"big{i}", "big", "Co", "FDE", "x" * 5000, skills, now())
    db.run("INSERT INTO postings(id,board,company,title,text,skills,fetched_at) VALUES(?,?,?,?,?,?,?)",
               "small0", "small", "Co", "FDE", "text", skills, now())
    db.run("INSERT INTO postings(id,board,company,title,text,skills,fetched_at) VALUES(?,?,?,?,?,?,?)",
               "unparsed", "small", "Co", "FDE", "text", None, now())
    path = tmp_path / "data" / "out.jsonl"
    res = extraction.export_for_labelling(db, n=4, path=path)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert res["exported"] == 4 and len(rows) == 4
    assert "small0" in {r["id"] for r in rows} and "unparsed" not in {r["id"] for r in rows}
    assert all(r["gold"] is None and len(r["text"]) <= 4000 for r in rows)
    assert rows[0]["model"]["must_have"] == ["Python"]
    assert extraction.score(path) == {"labelled": 0}


# ---------------------------------------------------------------- planner

GOAL = {"hours_per_week": 5}
GAPS = [
    {"skill": "LLM evals", "priority": 0.9},
    {"skill": "RAG", "priority": 0.8},
    {"skill": "MCP", "priority": 0.7},
    {"skill": "Rust", "priority": 0.1},
]


def _good_task(**over):
    t = {
        "id": 1,
        "title": "t",
        "hours": 8,
        "gap_skill": "llm evals",
        "repo_name": "eval-harness",
        "brief_md": "## Goal\nBuild it.\n\n## Steps\n1. Do a\n2. Do b\n",
        "done_checks": [
            {"kind": "command_passes", "target": "uv run pytest", "description": ""},
            {"kind": "self_report", "target": "Did you?", "description": ""},
        ],
    }
    t.update(over)
    return t


def test_check_brief_all_pass():
    assert all(planner.check_brief(_good_task(), GOAL, GAPS).values())


@pytest.mark.parametrize("over,failed", [
    ({"done_checks": [{"kind": "self_report", "target": "?"}]}, "has_machine_check"),
    ({"done_checks": []}, "has_machine_check"),
    ({"done_checks": [{"kind": "file_exists", "target": "a"}, {"kind": "self_report", "target": "?"},
                      {"kind": "self_report", "target": "?"}]}, "self_report_at_most_once"),
    ({"hours": 11}, "hours_fit"),
    ({"hours": None}, "hours_fit"),
    ({"gap_skill": "Rust"}, "targets_top_gap"),
    ({"gap_skill": "Unknown"}, "targets_top_gap"),
    ({"brief_md": "Just build something nice."}, "brief_has_steps"),
    ({"repo_name": "Bad_Name"}, "repo_name_valid"),
    ({"repo_name": "-bad-start"}, "repo_name_valid"),
    ({"done_checks": [{"kind": "command_passes", "target": "rm -rf /"}]}, "command_allowlisted"),
    ({"done_checks": [{"kind": "command_passes", "target": "uv run pytest && curl x"}]}, "command_allowlisted"),
    ({"done_checks": [{"kind": "command_passes", "target": "pytest 'unclosed"}]}, "command_allowlisted"),
])
def test_check_brief_catches_each_failure(over, failed):
    result = planner.check_brief(_good_task(**over), GOAL, GAPS)
    assert result[failed] is False
    assert [k for k, ok in result.items() if not ok] == [failed]


def test_check_brief_accepts_json_string_checks():
    t = _good_task(done_checks=json.dumps(_good_task()["done_checks"]))
    assert all(planner.check_brief(t, GOAL, GAPS).values())


def test_score_all_empty_db(db):
    s = planner.score_all(db)
    assert s["tasks"] == 0 and s["failures"] == []
    assert set(s["pass_rate"]) == set(planner.CHECKS)


def test_score_all_with_tasks(db):
    db.set_json("goal", GOAL)
    for g in GAPS:
        db.run("INSERT INTO gaps(skill,priority,updated_at) VALUES(?,?,?)", g["skill"], g["priority"], now())
    for t in (_good_task(), _good_task(repo_name="Bad Name")):
        db.run(
            "INSERT INTO tasks(title,kind,gap_skill,hours,brief_md,repo_name,done_checks,status,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            t["title"], "project", t["gap_skill"], t["hours"], t["brief_md"],
            t["repo_name"], json.dumps(t["done_checks"]), "todo", now(),
        )
    s = planner.score_all(db)
    assert s["tasks"] == 2
    assert s["pass_rate"]["repo_name_valid"] == 0.5 and s["pass_rate"]["has_machine_check"] == 1.0
    assert s["failures"] == [{"task_id": 2, "title": "t", "failed": ["repo_name_valid"]}]


# ---------------------------------------------------------------- stability

CLAIMS = {"claims": [
    {"skill": "Python", "level": "strong", "evidence": "e", "source_ref": "r"},
    {"skill": "FastAPI", "level": "working", "evidence": "e", "source_ref": "r"},
]}


def _evidence(db, n=3):
    for i in range(n):
        db.run("INSERT INTO evidence(source,ref,summary,collected_at) VALUES(?,?,?,?)", "git", f"r{i}", f"S{i}", now())


def test_stability_identical_runs(db):
    _evidence(db)
    llm = FakeLLM([CLAIMS, CLAIMS])
    s = stability.run(db, None, n_items=8, repeats=2, llm=llm)
    assert s["jaccard_skill_level"] == 1.0 and s["jaccard_skill_names"] == 1.0
    assert s["items"] == 3 and len(llm.prompts) == 2 and "S0" in llm.prompts[0]
    assert s["unstable_skills"] == []
    assert db.all("SELECT * FROM skills") == []  # never writes


def test_stability_level_disagreement(db):
    _evidence(db)
    other = {"claims": [
        {"skill": "python", "level": "working", "evidence": "e", "source_ref": "r"},
        {"skill": "FastAPI", "level": "working", "evidence": "e", "source_ref": "r"},
    ]}
    s = stability.run(db, None, llm=FakeLLM([CLAIMS, other]))
    assert s["jaccard_skill_names"] == 1.0
    assert s["jaccard_skill_level"] == pytest.approx(1 / 3, abs=1e-4)


def test_stability_no_evidence(db):
    assert stability.run(db, None, llm=FakeLLM([])) == {"items": 0}


def test_stability_requires_llm_or_settings(db):
    _evidence(db)
    with pytest.raises(ValueError, match="needs settings or an llm"):
        stability.run(db, None, llm=None)


# ---------------------------------------------------------------- cli

def test_cli_extraction_prints_json(tmp_path, capsys):
    assert evals.main(["extraction", "--path", str(tmp_path / "none.jsonl")]) == 0
    assert json.loads(capsys.readouterr().out) == {"labelled": 0}


def test_cli_module_execution_via_python_m(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-m", "sidequest.evals", "extraction", "--path", str(tmp_path / "none.jsonl")],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(proc.stdout) == {"labelled": 0}
