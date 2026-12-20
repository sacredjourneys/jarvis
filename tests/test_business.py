"""The business board: storage, voice-friendly matching, auto-sync, API, tools."""
import asyncio
import importlib
import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import business


@pytest.fixture
def ops(tmp_path, monkeypatch):
    """A fake Faro `_ops` folder and Instagram project, never the real ones."""
    faro = tmp_path / "faro-ops"
    (faro / "data").mkdir(parents=True)
    (faro / "data" / "leads-triaged.csv").write_text(
        "business_name,status,phone\n"
        "Casa Uno,new,+520000000001\nCasa Dos,contacted,+520000000002\n"
        "Casa Tres,replied,+520000000003\nCasa Cuatro,won,+520000000004\n"
        "Casa Cinco,bad_number,+520000000005\n", encoding="utf-8")
    today = date.today().isoformat()
    (faro / "data" / "touches.csv").write_text(
        "datetime,business_name,channel,kind,variant,status,text\n"
        f"{today}T10:00,Casa Uno,wa,first,a,sent,hola\n"
        f"{today}T11:00,Casa Dos,wa,first,a,sent,hola\n"
        f"{today}T12:00,Casa Dos,wa,reply,a,positive,si\n", encoding="utf-8")
    (faro / "data" / "owed.md").write_text(
        "# Faro: owed list\n\n"
        f"- [ ] due {today} · Casa Tres · send the first look to wa.me/529541234567 · pages · urgent\n"
        "- [x] ~~due 2026-12-01 · Old One · done thing · run~~ done\n", encoding="utf-8")
    ig = tmp_path / "ig"
    (ig / "data").mkdir(parents=True)
    month = date.today().strftime("%Y-%m")
    (ig / "queue.json").write_text(json.dumps([
        {"id": 1, "at": f"{month}-01T10:00:00", "status": "posted"},
        {"id": 2, "at": "2099-01-01T10:00:00", "status": "scheduled"},
    ]))
    (ig / "data" / "inbox.json").write_text(json.dumps([
        {"can_reply": True, "last_from_me": False},
        {"can_reply": True, "last_from_me": True},
    ]))
    monkeypatch.setenv("JARVIS_FARO_OPS", str(faro))
    monkeypatch.setenv("JARVIS_INSTAGRAM_DIR", str(ig))
    return faro, ig


def test_a_fresh_board_has_the_three_businesses_and_the_faro_goal():
    board = business.load_board()
    assert [b["id"] for b in board["businesses"]] == ["faro", "sacred", "brand"]
    assert board["goals"][0]["auto"] == "faro_won"
    assert business.board_path().is_file()


def test_add_update_and_finish_a_task_by_its_spoken_name():
    business.apply_change({"action": "add", "kind": "task",
                           "fields": {"business": "Faro Studio", "title": "Send Adelfa proposal",
                                      "priority": "high", "due": "tomorrow"}})
    business.apply_change({"action": "update", "kind": "task", "match": "adelfa",
                           "fields": {"status": "done"}})
    task = business.load_board()["tasks"][0]
    assert task["business"] == "faro" and task["status"] == "done" and task["done_at"]
    snap = business.snapshot()
    assert snap["stats"]["per"]["faro"]["done_today"] == 1


def test_an_ambiguous_name_is_asked_about_not_guessed():
    for t in ("Call Casa Uno", "Call Casa Dos"):
        business.apply_change({"action": "add", "kind": "task",
                               "fields": {"business": "faro", "title": t}})
    with pytest.raises(business.BoardError, match="more than one"):
        business.apply_change({"action": "update", "kind": "task", "match": "call casa",
                               "fields": {"status": "done"}})


def test_bad_input_is_refused_with_a_sentence():
    with pytest.raises(business.BoardError):
        business.apply_change({"action": "add", "kind": "task", "fields": {"title": "No business"}})
    with pytest.raises(business.BoardError):
        business.apply_change({"action": "add", "kind": "money",
                               "fields": {"business": "faro", "title": "x", "amount": "lots"}})
    with pytest.raises(business.BoardError):
        business.apply_change({"action": "explode", "kind": "task", "fields": {}})


def test_money_in_pesos_counts_toward_revenue_in_dollars(monkeypatch):
    monkeypatch.setenv("JARVIS_MXN_PER_USD", "20")
    business.apply_change({"action": "add", "kind": "money",
                           "fields": {"business": "faro", "title": "Tierra retainer",
                                      "type": "income", "amount": "8,500", "currency": "pesos"}})
    business.apply_change({"action": "add", "kind": "money",
                           "fields": {"business": "faro", "title": "Villa Direct",
                                      "type": "income", "amount": 850}})
    per = business.snapshot()["stats"]["per"]
    assert per["faro"]["revenue_month"] == 425 + 850
    assert per["all"]["revenue_month"] == 425 + 850
    assert per["sacred"]["revenue_month"] == 0


def test_a_broken_board_file_is_kept_aside_not_lost():
    business.board_path().write_text("{not json")
    board = business.load_board()
    assert board["tasks"] == []
    assert list(business.business_dir().glob("board.broken-*.json"))


def test_sync_reads_faro_and_instagram_without_phone_numbers(ops):
    s = business.sync()
    f = s["faro"]
    assert f["pipeline"] == {"new": 1, "contacted": 1, "replied": 1, "won": 1, "lost": 0, "dead": 1}
    today = date.today().isoformat()
    assert f["outreach_daily"][today] == {"sent": 2, "replies": 1}
    assert [o["who"] for o in f["owed"]] == ["Casa Tres"]
    assert f["owed"][0]["owner"] == "pages"
    b = s["brand"]
    assert b["posted_month"] == 1 and b["scheduled"] == 1 and b["dms_waiting"] == 1
    assert "+52" not in business.sync_path().read_text()
    assert "9541234567" not in business.sync_path().read_text()
    assert "[number]" in f["owed"][0]["what"]


def test_the_faro_goal_counts_won_leads_from_sync(ops):
    business.sync()
    goal = business.snapshot()["stats"]["goals"][0]
    assert goal["current"] == 1 and goal["target"] == 3
    assert goal["progress"] == pytest.approx(1 / 3, abs=0.001)


def test_sync_with_no_folders_is_simply_unavailable(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_FARO_OPS", str(tmp_path / "nope"))
    monkeypatch.setenv("JARVIS_INSTAGRAM_DIR", str(tmp_path / "nope2"))
    s = business.sync()
    assert s["faro"] == {"available": False} and s["brand"] == {"available": False}


def test_spoken_status_mentions_pipeline_promises_and_tasks(ops):
    business.sync()
    business.apply_change({"action": "add", "kind": "task",
                           "fields": {"business": "faro", "title": "Follow up Casa Dos"}})
    text = business.spoken_status("faro")
    assert "1 won" in text and "Casa Tres" in text and "Follow up Casa Dos" in text
    assert "Sacred" not in text


@pytest.fixture
def client(monkeypatch):
    import server
    importlib.reload(server)
    with TestClient(server.app, headers={"Origin": "http://localhost:5173"}) as c:
        yield c, server


def test_the_api_reads_and_changes_the_board(client):
    c, _ = client
    r = c.get("/api/business")
    assert r.status_code == 200 and "board" in r.json() and "stats" in r.json()
    r = c.post("/api/business", json={"action": "add", "kind": "client",
                                       "fields": {"business": "faro", "title": "Adelfa Suites",
                                                  "stage": "proposal", "value": 6500,
                                                  "currency": "MXN"}})
    assert r.status_code == 200 and r.json()["item"]["stage"] == "proposal"
    r = c.post("/api/business", json={"action": "update", "kind": "client", "match": "adelfa",
                                       "fields": {"stage": "won"}})
    assert r.status_code == 400 and "stage" in r.json()["error"]


def test_a_foreign_page_cannot_change_the_board(client):
    c, server = client
    with TestClient(server.app, headers={"Origin": "https://evil.example"}) as bad:
        r = bad.post("/api/business", json={"action": "add", "kind": "task",
                                             "fields": {"business": "faro", "title": "x"}})
    assert r.status_code in (401, 403)


def test_the_voice_tools(client):
    _, server = client
    said = asyncio.run(server.tool_business_update({
        "action": "add", "kind": "goal", "business": "sacred",
        "fields": {"title": "12 people for the March retreat", "target": 12, "current": 4}}))
    assert said.startswith("Added goal")
    status = asyncio.run(server.tool_business_status({"business": "sacred"}))
    assert "4 of 12" in status
    nope = asyncio.run(server.tool_business_update({"action": "update", "kind": "task",
                                                    "match": "nothing like this"}))
    assert "can't find" in nope


def test_the_writer_is_gated_and_the_reader_taints():
    import server
    assert "business_update" in server.ACTING_TOOLS
    assert "business_status" in server.TAINTING_TOOLS
    # Read-then-change is the normal flow, so a tainted turn may still
    # change the board; the board is on screen and every change is logged.
    assert server._untrusted_content_refusal("business_update", True, "a web page") is None
    # The memory writers stay closed.
    assert server._untrusted_content_refusal("remember", True, "a web page")


def _transcript(path, title, recap, when):
    lines = [
        {"type": "user", "message": {"content": "hi"}, "timestamp": when},
        {"type": "assistant", "timestamp": when, "message": {"content": [
            {"type": "text", "text": "Working on it."},
            {"type": "tool_use", "name": "mcp__ccd_turn__wrap_up", "input": {"recap": recap}}]}},
        {"type": "custom-title", "customTitle": title},
    ]
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")


def test_claude_sessions_are_filed_by_folder_or_title(tmp_path):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    home = tmp_path / "home"
    root = tmp_path / "claude-projects"
    faro = root / business._history_folder_name(home / "Desktop/Faro Studio")
    scratch = root / business._history_folder_name(
        home / "Library/Application Support/Claude/scratch-workspaces/x/y/scratch-1")
    other = root / business._history_folder_name(home / "projects/unrelated")
    for d in (faro, scratch, other):
        d.mkdir(parents=True)
    _transcript(faro / "aaaa1111.jsonl", "Faro outreach: daily run",
                "Sent 20 openers; call wa.me/529541234567 tomorrow.", now)
    _transcript(faro / "old.jsonl", "Old Faro thing", "old", "2020-01-01T00:00:00.000Z")
    _transcript(scratch / "bbbb2222.jsonl", "Sacred Journeys retreat page", "Essay is live.", now)
    _transcript(scratch / "cccc3333.jsonl", "Computer cleanup", "28 GB freed.", now)
    _transcript(other / "dddd4444.jsonl", "Faro but elsewhere", "nope", now)

    s = business.sync_sessions(root, home=home)
    by = s["by_business"]
    assert [w["title"] for w in by["faro"]] == ["Faro outreach: daily run"]
    assert "9541234567" not in by["faro"][0]["recap"] and "[number]" in by["faro"][0]["recap"]
    assert [w["title"] for w in by["sacred"]] == ["Sacred Journeys retreat page"]
    assert by["brand"] == []


def test_recent_work_is_read_back_by_voice(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    root = tmp_path / "cp"
    d = root / business._history_folder_name(Path.home() / "Desktop/sacredjourneysretreats.com")
    d.mkdir(parents=True)
    _transcript(d / "eeee5555.jsonl", "Set up Sacred Journeys", "Vincent's essay is live.", now)
    monkeypatch.setenv("JARVIS_CLAUDE_PROJECTS", str(root))
    monkeypatch.setenv("JARVIS_FARO_OPS", str(tmp_path / "none"))
    monkeypatch.setenv("JARVIS_INSTAGRAM_DIR", str(tmp_path / "none"))
    business.sync()
    assert "Vincent's essay is live." in business.spoken_status("sacred")


def test_sessions_are_found_by_their_own_titles():
    """Found live: "Faro HQ" resolved to nothing, because only the folder-
    based voice name ("the fifth Faro Studio") was ever matched."""
    import session_watch as sw

    def conv(sid, title, steerable=True):
        return sw.SessionState(session_id=sid, project="Faro Studio", cwd="/x/Faro Studio",
                               voice_name=f"the {sid} Faro Studio", roster_name=title,
                               steerable=steerable, state=sw.IDLE)

    snap = sw.Snapshot(sessions=[
        conv("first", "Faro HQ: business, website & weekly reviews"),
        conv("second", "Faro: website, pages & proposals"),
        conv("third", "Faro outreach: daily run", steerable=False),
        conv("fourth", "Faro outreach: daily run", steerable=True),
    ])
    assert [s.session_id for s in snap.resolve("faro hq")] == ["first"]
    assert [s.session_id for s in snap.resolve("the Faro HQ session")] == ["first"]
    # Speech-to-text writes "Faro" as "pharaoh".
    assert [s.session_id for s in snap.resolve("pharaoh hq")] == ["first"]
    assert [s.session_id for s in snap.resolve("the Pharaoh HQ session")] == ["first"]
    assert [s.session_id for s in snap.resolve("faro website pages")] == ["second"]
    # two copies of one titled session: the one that can be messaged is meant
    assert [s.session_id for s in snap.resolve("faro outreach")] == ["fourth"]
    assert len(snap.resolve("faro studio")) == 4
