import json
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest.agents import posts
from sidequest.config import Settings
from sidequest.db import DB, now
from sidequest.llm import LLMError
from sidequest.routes.posts import router


class FakeLLM:
    def __init__(self, outputs=None):
        self.outputs = list(outputs or [])
        self.prompts = []
        self.systems = []

    def structured(self, system, prompt, schema, effort="medium"):
        self.systems.append(system)
        self.prompts.append(prompt)
        if not self.outputs:
            raise LLMError("FakeLLM ran out of outputs")
        val = self.outputs.pop(0)
        if isinstance(val, Exception):
            raise val
        return schema.model_validate(val)

    def chat(self, system, messages, effort="medium"):
        return "ok"


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _insert_task(
    db: DB,
    title="Build Realtime Evaluation Pipeline",
    kind="project",
    gap_skill="LLM evals",
    why_now="Critical for FDE role",
    hours=10.0,
    brief_md="# Eval Pipeline\nStream and score inputs.",
    repo_name="eval-stream",
    repo_path="/tmp/eval-stream",
    url="https://github.com/example/eval-stream",
    done_checks=None,
    status="verified",
    verified_at=None,
):
    if done_checks is None:
        done_checks = [
            {"name": "unit tests pass", "passed": True, "detail": "pytest: 14 passed"},
            {"name": "benchmark latency", "passed": True, "detail": "p95 latency under 120ms"},
        ]
    tid = db.run(
        "INSERT INTO tasks(title, kind, gap_skill, why_now, hours, brief_md, repo_name, repo_path, url, done_checks, status, created_at, verified_at) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        title,
        kind,
        gap_skill,
        why_now,
        hours,
        brief_md,
        repo_name,
        repo_path,
        url,
        json.dumps(done_checks),
        status,
        now(),
        verified_at or now(),
    )
    return db.one("SELECT * FROM tasks WHERE id=?", tid)


def test_only_verified_tasks_get_drafts_and_run_does_not_duplicate(db, tmp_path):
    # Insert tasks with different statuses: todo, doing, skipped, verified
    t_todo = _insert_task(db, title="Todo Task", status="todo")
    t_doing = _insert_task(db, title="Doing Task", status="doing")
    t_skipped = _insert_task(db, title="Skipped Task", status="skipped")
    t_verified = _insert_task(db, title="Verified Task 1", status="verified")

    fake_output = {
        "hook_options": [
            "We built a streaming eval pipeline.",
            "Why testing LLMs in production is hard.",
            "From batch evals to realtime streaming.",
        ],
        "draft_md": "I spent the last week building a streaming eval pipeline. Here is the architecture and what I learned...",
    }
    fake_llm = FakeLLM(outputs=[fake_output])
    settings = Settings()

    # First run: should only draft for the verified task
    summary1 = posts.run(db, settings, llm=fake_llm)
    assert "drafted 1 posts" in summary1

    all_posts = posts.list_posts(db)
    assert len(all_posts) == 1
    assert all_posts[0]["task_id"] == t_verified["id"]
    assert all_posts[0]["task_title"] == "Verified Task 1"
    assert all_posts[0]["status"] == "draft"
    assert len(all_posts[0]["hook_options"]) == 3

    # Ensure unverified tasks were never drafted
    assert db.one("SELECT id FROM posts WHERE task_id=?", t_todo["id"]) is None
    assert db.one("SELECT id FROM posts WHERE task_id=?", t_doing["id"]) is None
    assert db.one("SELECT id FROM posts WHERE task_id=?", t_skipped["id"]) is None

    # Second run: should not duplicate, nothing new to draft
    summary2 = posts.run(db, settings, llm=fake_llm)
    assert "no new verified tasks to draft" in summary2
    assert len(posts.list_posts(db)) == 1


def test_run_caps_at_three_tasks_per_run(db, tmp_path):
    # Insert 4 verified tasks
    for i in range(4):
        _insert_task(db, title=f"Verified Task {i+1}", status="verified")

    sample_post = {
        "hook_options": ["Hook A", "Hook B", "Hook C"],
        "draft_md": "Post body text...",
    }
    # Provide 3 outputs for the first run
    fake_llm = FakeLLM(outputs=[sample_post, sample_post, sample_post])
    settings = Settings()

    summary = posts.run(db, settings, llm=fake_llm)
    assert "drafted 3 posts" in summary
    assert len(posts.list_posts(db)) == 3

    # Next run drafts the 4th task
    fake_llm_next = FakeLLM(outputs=[sample_post])
    summary_next = posts.run(db, settings, llm=fake_llm_next)
    assert "drafted 1 posts" in summary_next
    assert len(posts.list_posts(db)) == 4


def test_works_whether_or_not_articles_table_exists(db):
    task = _insert_task(db, title="Task without articles table", status="verified")
    fake_output = {
        "hook_options": ["Hook 1", "Hook 2", "Hook 3"],
        "draft_md": "Post drafted without articles table existing.",
    }
    fake_llm = FakeLLM(outputs=[fake_output])

    # 1. Verify sqlite_master has no articles table
    assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='articles'") is None
    post_res = posts.draft_for_task(db, fake_llm, task["id"])
    assert post_res["task_id"] == task["id"]
    assert "Read-First Article Title: None" in fake_llm.prompts[0]

    # 2. Now create the articles table and insert an article for a second task
    task2 = _insert_task(db, title="Task with articles table", status="verified")
    with db.conn() as c:
        c.execute(
            "CREATE TABLE articles (id INTEGER PRIMARY KEY, task_id INTEGER, title TEXT, body_md TEXT)"
        )
        c.execute(
            "INSERT INTO articles (task_id, title, body_md) VALUES (?, ?, ?)",
            (task2["id"], "Primer: Realtime Eval Architectures", "# Primer..."),
        )

    fake_output2 = {
        "hook_options": ["Hook X", "Hook Y", "Hook Z"],
        "draft_md": "Post drafted with article context.",
    }
    fake_llm2 = FakeLLM(outputs=[fake_output2])
    post_res2 = posts.draft_for_task(db, fake_llm2, task2["id"])
    assert post_res2["task_id"] == task2["id"]
    assert "Read-First Article Title: Primer: Realtime Eval Architectures" in fake_llm2.prompts[0]


def test_prompt_contains_notes_and_invalid_status_is_rejected(db):
    task = _insert_task(db, title="Task with Notes", status="verified")
    db.run(
        "INSERT INTO task_events(task_id, kind, detail, at) VALUES(?, ?, ?, ?)",
        task["id"],
        "note",
        "Encountered race condition in token buffer; fixed by using asyncio.Queue",
        now(),
    )
    db.run(
        "INSERT INTO task_events(task_id, kind, detail, at) VALUES(?, ?, ?, ?)",
        task["id"],
        "note",
        "Benchmarked p95 latency at 85ms on M2 Max",
        now(),
    )
    # Also add a non-note event to ensure only 'note' kinds are treated as notes
    db.run(
        "INSERT INTO task_events(task_id, kind, detail, at) VALUES(?, ?, ?, ?)",
        task["id"],
        "status_change",
        "Changed status to verified",
        now(),
    )

    fake_output = {
        "hook_options": ["Hook 1", "Hook 2", "Hook 3"],
        "draft_md": "Post mentioning the race condition and queue fix.",
    }
    fake_llm = FakeLLM(outputs=[fake_output])
    post = posts.draft_for_task(db, fake_llm, task["id"])

    # Verify prompt contains both notes
    prompt = fake_llm.prompts[0]
    assert "Encountered race condition in token buffer" in prompt
    assert "Benchmarked p95 latency at 85ms" in prompt
    assert "Changed status to verified" not in prompt

    # Verify invalid status is rejected
    with pytest.raises(ValueError, match="invalid status 'published'"):
        posts.set_status(db, post["id"], "published")

    # Verify valid statuses work
    updated = posts.set_status(db, post["id"], "posted")
    assert updated["status"] == "posted"

    updated_discarded = posts.set_status(db, post["id"], "discarded")
    assert updated_discarded["status"] == "discarded"


def test_draft_for_task_upserts_and_updates_draft(db):
    task = _insert_task(db, title="Task for Upsert", status="verified")
    fake_output1 = {
        "hook_options": ["Hook 1", "Hook 2", "Hook 3"],
        "draft_md": "First draft text.",
    }
    fake_output2 = {
        "hook_options": ["Hook A", "Hook B", "Hook C"],
        "draft_md": "Redrafted text with updated engineering insights.",
    }
    fake_llm = FakeLLM(outputs=[fake_output1, fake_output2])

    post1 = posts.draft_for_task(db, fake_llm, task["id"])
    assert post1["draft_md"] == "First draft text."

    # Mark as posted
    posts.set_status(db, post1["id"], "posted")

    # Re-drafting upserts and resets status to 'draft'
    post2 = posts.draft_for_task(db, fake_llm, task["id"])
    assert post2["id"] == post1["id"]
    assert post2["draft_md"] == "Redrafted text with updated engineering insights."
    assert post2["status"] == "draft"

    # Test update_draft directly
    updated = posts.update_draft(db, post1["id"], "User manually edited text.")
    assert updated["draft_md"] == "User manually edited text."


def test_routes(tmp_path, monkeypatch):
    test_db = DB(tmp_path / "routes.db")
    settings = Settings()

    monkeypatch.setattr("sidequest.routes.posts.open_db", lambda: (test_db, settings))

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    # 1. GET /api/posts when empty
    res = client.get("/api/posts")
    assert res.status_code == 200
    assert res.json() == []

    # 2. POST /api/posts/task/999 (missing task -> 404)
    res = client.post("/api/posts/task/999")
    assert res.status_code == 404
    assert "not found" in res.json()["detail"]

    # 3. Insert task and mock for_agent to return FakeLLM
    task = _insert_task(test_db, title="API Task", status="verified")
    fake_llm = FakeLLM(
        outputs=[
            {
                "hook_options": ["Opt 1", "Opt 2", "Opt 3"],
                "draft_md": "Post drafted via API route.",
            }
        ]
    )
    monkeypatch.setattr("sidequest.routes.posts.for_agent", lambda s, name: fake_llm)

    res = client.post(f"/api/posts/task/{task['id']}")
    assert res.status_code == 200
    data = res.json()
    assert data["task_id"] == task["id"]
    assert data["task_title"] == "API Task"
    assert data["draft_md"] == "Post drafted via API route."
    assert data["hook_options"] == ["Opt 1", "Opt 2", "Opt 3"]
    post_id = data["id"]

    # 4. GET /api/posts
    res = client.get("/api/posts")
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 1
    assert items[0]["id"] == post_id
    assert items[0]["task_title"] == "API Task"
    assert isinstance(items[0]["hook_options"], list)

    # 5. GET /api/posts/{post_id}
    res = client.get(f"/api/posts/{post_id}")
    assert res.status_code == 200
    assert res.json()["id"] == post_id

    res = client.get("/api/posts/8888")
    assert res.status_code == 404

    # 6. PATCH /api/posts/{post_id} with invalid status -> 400
    res = client.patch(f"/api/posts/{post_id}", json={"status": "invalid_status"})
    assert res.status_code == 400
    assert "invalid status" in res.json()["detail"]

    # 7. PATCH /api/posts/{post_id} with valid status and draft_md
    res = client.patch(
        f"/api/posts/{post_id}",
        json={"status": "posted", "draft_md": "Edited post content."},
    )
    assert res.status_code == 200
    updated_data = res.json()
    assert updated_data["status"] == "posted"
    assert updated_data["draft_md"] == "Edited post content."

    # 8. PATCH missing post -> 404
    res = client.patch("/api/posts/8888", json={"status": "draft"})
    assert res.status_code == 404

    # 9. POST LLMError converts to 502
    task2 = _insert_task(test_db, title="API Task 2", status="verified")
    failing_llm = FakeLLM(outputs=[LLMError("LLM quota exceeded")])
    monkeypatch.setattr("sidequest.routes.posts.for_agent", lambda s, name: failing_llm)

    res = client.post(f"/api/posts/task/{task2['id']}")
    assert res.status_code == 502
    assert "LLM quota exceeded" in res.json()["detail"]
