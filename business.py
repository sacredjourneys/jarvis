"""
business.py — Trevor's business board: goals, tasks, clients, money, activity.

Two files under `<data-dir>/jarvis/business/`:

- `board.json` is OWNED by JARVIS. Voice (`business_update`) and clicks on the
  page (`POST /api/business`) change it, one validated change at a time, and
  every write is atomic. It never holds a phone number.
- `sync.json` is COMPUTED by `sync()` from other projects' files and
  overwritten whole each time. Nothing edits it, and sync never writes into
  another project: those folders are read-only to JARVIS.

Pure where it can be: every function takes its paths from `data_paths` or an
argument, so the test suite points it at a temporary folder.
"""
from __future__ import annotations

import csv
import json
import os
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import data_paths

BUSINESSES = [
    {"id": "faro", "name": "Faro Studio"},
    {"id": "sacred", "name": "Sacred Journeys"},
    {"id": "brand", "name": "Personal brand"},
]
BUSINESS_IDS = [b["id"] for b in BUSINESSES]
_ALIASES = {
    "faro": "faro", "faro studio": "faro", "faro studios": "faro", "pharaoh": "faro",
    "sacred": "sacred", "sacred journeys": "sacred", "sacred journey": "sacred",
    "retreat": "sacred", "retreats": "sacred",
    "brand": "brand", "personal brand": "brand", "personal": "brand",
    "instagram": "brand", "content": "brand", "my brand": "brand",
}

KINDS = ("goal", "task", "client", "money")
TASK_STATUSES = ("todo", "doing", "done")
TASK_OWNERS = ("you", "jarvis")
PRIORITIES = ("low", "normal", "high")
CLIENT_STAGES = ("lead", "talking", "proposal", "active", "done", "lost")
MONEY_KINDS = ("income", "owed", "spend")
CURRENCIES = ("USD", "MXN")
GOAL_AUTO = ("faro_won", "brand_posted_month")

MAX_TEXT = 240
MAX_ITEMS = 500
MAX_ACTIVITY = 200
SYNC_EVERY_SEC = 600

_lock = threading.RLock()


class BoardError(ValueError):
    """A change the board refused, with a sentence fit to say aloud."""


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def business_dir() -> Path:
    d = data_paths.brain_home() / "business"
    d.mkdir(parents=True, exist_ok=True)
    return d


def board_path() -> Path:
    return business_dir() / "board.json"


def sync_path() -> Path:
    return business_dir() / "sync.json"


def faro_ops_dir() -> Path:
    return Path(os.path.expanduser(
        os.getenv("JARVIS_FARO_OPS", "~/Desktop/Faro Studio/_ops")))


def instagram_dir() -> Path:
    return Path(os.path.expanduser(
        os.getenv("JARVIS_INSTAGRAM_DIR", "~/projects/trevor-instagram")))


def mxn_per_usd() -> float:
    try:
        v = float(os.getenv("JARVIS_MXN_PER_USD", "19"))
        return v if v > 0 else 19.0
    except ValueError:
        return 19.0


# ---------------------------------------------------------------------------
# Load / save
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def empty_board() -> dict:
    return {
        "version": 1,
        "businesses": [dict(b) for b in BUSINESSES],
        "goals": [{
            "id": "g-faro-clients", "business": "faro",
            "title": "3 paying clients this month", "target": 3, "current": 0,
            "unit": "clients", "auto": "faro_won", "due": "", "created_at": _now_iso(),
        }],
        "tasks": [], "clients": [], "money": [], "activity": [],
    }


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    os.replace(tmp, path)


def load_board() -> dict:
    with _lock:
        p = board_path()
        try:
            board = json.loads(p.read_text())
            if not isinstance(board, dict):
                raise ValueError
        except FileNotFoundError:
            board = empty_board()
            _write_json(p, board)
            return board
        except (ValueError, OSError):
            # A hand-edited file that no longer parses is kept, not overwritten.
            bad = p.with_name(f"board.broken-{int(time.time())}.json")
            try:
                os.replace(p, bad)
            except OSError:
                pass
            board = empty_board()
            _write_json(p, board)
            return board
        for key in ("goals", "tasks", "clients", "money", "activity"):
            if not isinstance(board.get(key), list):
                board[key] = []
        board["businesses"] = [dict(b) for b in BUSINESSES]
        return board


def save_board(board: dict) -> None:
    with _lock:
        _write_json(board_path(), board)


def load_sync() -> dict:
    try:
        d = json.loads(sync_path().read_text())
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError, OSError):
        return {}


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def normalize_business(value) -> str:
    v = re.sub(r"\s+", " ", str(value or "").strip().lower())
    if v in BUSINESS_IDS:
        return v
    if v in _ALIASES:
        return _ALIASES[v]
    for alias, bid in _ALIASES.items():
        if alias in v:
            return bid
    raise BoardError(
        "Which business is that for, sir: Faro Studio, Sacred Journeys or your personal brand?")


def _text(value, field: str, required: bool = False) -> str:
    s = re.sub(r"[\r\n\t]+", " ", str(value or "")).strip()
    if required and not s:
        raise BoardError(f"I need a {field} for that.")
    return s[:MAX_TEXT]


def _choice(value, options, field: str, default: str) -> str:
    v = str(value or "").strip().lower()
    if not v:
        return default
    if v in options:
        return v
    aliases = {"to do": "todo", "to-do": "todo", "in progress": "doing",
               "working": "doing", "finished": "done", "complete": "done",
               "completed": "done", "me": "you", "trevor": "you", "mine": "you"}
    if aliases.get(v) in options:
        return aliases[v]
    raise BoardError(f"{field} has to be one of: {', '.join(options)}.")


def _number(value, field: str, required: bool = False) -> Optional[float]:
    if value is None or str(value).strip() == "":
        if required:
            raise BoardError(f"I need a number for {field}.")
        return None
    try:
        s = str(value).replace(",", "").replace("$", "").strip()
        n = float(s)
    except ValueError:
        raise BoardError(f"{field} has to be a number.")
    if n != n or abs(n) > 1e9:
        raise BoardError(f"{field} has to be a sensible number.")
    return int(n) if n.is_integer() else round(n, 2)


def _date(value, field: str) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    low = s.lower()
    today = date.today()
    if low == "today":
        return today.isoformat()
    if low == "tomorrow":
        return (today + timedelta(days=1)).isoformat()
    try:
        return date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        raise BoardError(f"{field} has to be a date like 2026-12-31.")


def _clean_fields(kind: str, f: dict, existing: Optional[dict] = None) -> dict:
    """Return only the allowed fields for `kind`, validated. `existing` makes
    every field optional (an update)."""
    upd = existing is not None
    out: dict = {}

    def has(k):
        return k in f and f[k] is not None

    if has("business") or not upd:
        out["business"] = normalize_business(f.get("business"))
    if has("title") or not upd:
        out["title"] = _text(f.get("title"), "title", required=not upd)

    if kind == "goal":
        if has("target") or not upd:
            out["target"] = _number(f.get("target"), "target", required=not upd)
        if has("current"):
            out["current"] = _number(f.get("current"), "current") or 0
        elif not upd:
            out["current"] = 0
        if has("unit") or not upd:
            out["unit"] = _text(f.get("unit"), "unit")
        if has("due") or not upd:
            out["due"] = _date(f.get("due"), "due")
        if has("auto"):
            a = str(f.get("auto") or "").strip()
            out["auto"] = a if a in GOAL_AUTO else ""
    elif kind == "task":
        if has("status") or not upd:
            out["status"] = _choice(f.get("status"), TASK_STATUSES, "status", "todo")
        if has("owner") or not upd:
            out["owner"] = _choice(f.get("owner"), TASK_OWNERS, "owner", "you")
        if has("priority") or not upd:
            out["priority"] = _choice(f.get("priority"), PRIORITIES, "priority", "normal")
        if has("due") or not upd:
            out["due"] = _date(f.get("due"), "due")
        if has("note") or not upd:
            out["note"] = _text(f.get("note"), "note")
    elif kind == "client":
        if has("stage") or not upd:
            out["stage"] = _choice(f.get("stage"), CLIENT_STAGES, "stage", "talking")
        if has("value") or not upd:
            out["value"] = _number(f.get("value"), "value")
        if has("currency") or not upd:
            out["currency"] = (str(f.get("currency") or "USD").strip().upper()
                               if str(f.get("currency") or "USD").strip().upper() in CURRENCIES
                               else "USD")
        if has("next_step") or not upd:
            out["next_step"] = _text(f.get("next_step"), "next step")
        if has("due") or not upd:
            out["due"] = _date(f.get("due"), "due")
    elif kind == "money":
        if has("type") or not upd:
            out["type"] = _choice(f.get("type"), MONEY_KINDS, "type", "income")
        if has("amount") or not upd:
            out["amount"] = _number(f.get("amount"), "amount", required=not upd)
        if has("currency") or not upd:
            cur = str(f.get("currency") or "USD").strip().upper()
            if cur in ("PESOS", "PESO", "MX$", "MXN$"):
                cur = "MXN"
            out["currency"] = cur if cur in CURRENCIES else "USD"
        if has("date") or not upd:
            out["date"] = _date(f.get("date"), "date") or date.today().isoformat()
    return out


# ---------------------------------------------------------------------------
# Changes
# ---------------------------------------------------------------------------

def _collection(kind: str) -> str:
    if kind not in KINDS:
        raise BoardError(f"I keep goals, tasks, clients and money, not '{kind}'.")
    return {"goal": "goals", "task": "tasks", "client": "clients", "money": "money"}[kind]


def find_item(items: list, match: str = "", item_id: str = "",
              business: str = "") -> dict:
    """By id, else by title: exact, then contains. Ambiguity is refused rather
    than guessed, because the wrong task ticked off is worse than a question."""
    if item_id:
        for it in items:
            if it.get("id") == item_id:
                return it
        raise BoardError("I can't find that one on the board.")
    m = re.sub(r"\s+", " ", str(match or "").strip().lower())
    if not m:
        raise BoardError("Which one do you mean?")
    pool = [it for it in items if not business or it.get("business") == business]
    exact = [it for it in pool if str(it.get("title", "")).lower() == m]
    if len(exact) == 1:
        return exact[0]
    hits = [it for it in pool if m in str(it.get("title", "")).lower()]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        words = [w for w in m.split() if len(w) > 2]
        hits = [it for it in pool
                if words and all(w in str(it.get("title", "")).lower() for w in words)]
        if len(hits) == 1:
            return hits[0]
    if not hits:
        raise BoardError(f"I can't find '{match}' on the board.")
    names = "; ".join(str(h.get("title")) for h in hits[:4])
    raise BoardError(f"That matches more than one: {names}. Which one?")


def _log(board: dict, business: str, text: str) -> None:
    board["activity"].insert(0, {"at": _now_iso(), "business": business, "text": text[:MAX_TEXT]})
    del board["activity"][MAX_ACTIVITY:]


def apply_change(change: dict, source: str = "voice") -> dict:
    """One change: {action: add|update|remove, kind, id?, match?, business?, fields}.
    Returns {"item": ..., "said": a short sentence}. Raises BoardError."""
    if not isinstance(change, dict):
        raise BoardError("That change didn't make sense to me.")
    action = str(change.get("action") or "").strip().lower()
    kind = str(change.get("kind") or "").strip().lower()
    coll = _collection(kind)
    fields = change.get("fields") or {}
    if not isinstance(fields, dict):
        raise BoardError("That change didn't make sense to me.")
    with _lock:
        board = load_board()
        items = board[coll]
        if action == "add":
            if len(items) >= MAX_ITEMS:
                raise BoardError("The board is full for that; tidy some old ones first.")
            item = _clean_fields(kind, fields)
            item["id"] = f"{kind[0]}-{uuid.uuid4().hex[:8]}"
            item["created_at"] = _now_iso()
            if kind == "task" and item.get("status") == "done":
                item["done_at"] = _now_iso()
            items.append(item)
            said = f"Added {kind} {item['title']}."
        elif action in ("update", "remove"):
            scope = ""
            if change.get("business"):
                scope = normalize_business(change.get("business"))
            item = find_item(items, str(change.get("match") or ""),
                             str(change.get("id") or ""), scope)
            if action == "remove":
                items.remove(item)
                said = f"Removed {kind} {item.get('title')}."
            else:
                upd = _clean_fields(kind, fields, existing=item)
                was_done = item.get("status") == "done"
                item.update(upd)
                if kind == "task":
                    if item.get("status") == "done" and not was_done:
                        item["done_at"] = _now_iso()
                    elif item.get("status") != "done":
                        item.pop("done_at", None)
                item["updated_at"] = _now_iso()
                said = f"Updated {kind} {item.get('title')}."
        else:
            raise BoardError("I can add, update or remove, sir.")
        _log(board, item.get("business", ""), said.rstrip(".") + (f" ({source})" if source != "voice" else ""))
        save_board(board)
        return {"item": item, "said": said}


# ---------------------------------------------------------------------------
# Auto-sync (read-only on other projects)
# ---------------------------------------------------------------------------

_OWED_LINE = re.compile(
    r"^\s*-\s*\[\s\]\s*due\s+(\d{4}-\d{2}-\d{2})[ \t]*·[ \t]*([^·\x00-\x1f\x7f-\x9f  ]+?)[ \t]*·[ \t]*([^·\x00-\x1f\x7f-\x9f  ]+?)[ \t]*(?:·[ \t]*([^·\x00-\x1f\x7f-\x9f  ]+?))?[ \t]*(?:·[^\x00-\x1f\x7f-\x9f  ]*)?")


_PHONE = re.compile(r"\+?\d[\d\s().-]{6,}\d")


def _no_phones(s: str) -> str:
    """Phone numbers stay in `_ops`: anything with 8+ digits in a run of
    digits and separators is replaced, whatever else the line says."""
    return _PHONE.sub(lambda m: "[number]" if sum(c.isdigit() for c in m.group()) >= 8 else m.group(), s)


def sync_faro(ops: Path) -> dict:
    data = ops / "data"
    out: dict = {"available": False}
    leads = data / "leads-triaged.csv"
    if not leads.is_file():
        return out
    out["available"] = True
    counts = {"new": 0, "contacted": 0, "replied": 0, "won": 0, "lost": 0, "dead": 0}
    try:
        with leads.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                st = (row.get("status") or "").strip().lower()
                if st in counts:
                    counts[st] += 1
                elif st in ("bad_number", "same_number", "skipped", "optout"):
                    counts["dead"] += 1
    except (OSError, csv.Error):
        pass
    out["pipeline"] = counts
    out["leads_total"] = sum(counts.values())

    daily: dict = {}
    touches = data / "touches.csv"
    if touches.is_file():
        try:
            with touches.open(encoding="utf-8-sig", newline="") as fh:
                for row in csv.DictReader(fh):
                    day = (row.get("datetime") or "")[:10]
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                        continue
                    d = daily.setdefault(day, {"sent": 0, "replies": 0})
                    st = (row.get("status") or "").strip().lower()
                    kind = (row.get("kind") or "").strip().lower()
                    if st == "sent":
                        d["sent"] += 1
                    if st in ("replied", "positive"):
                        d["replies"] += 1
        except (OSError, csv.Error):
            pass
    out["outreach_daily"] = dict(sorted(daily.items())[-60:])

    owed = []
    owed_md = data / "owed.md"
    if owed_md.is_file():
        try:
            for line in owed_md.read_text(encoding="utf-8").splitlines():
                m = _OWED_LINE.fullmatch(line)
                if m:
                    owed.append({"due": m.group(1), "who": _no_phones(m.group(2).strip())[:80],
                                 "what": _no_phones(m.group(3).strip())[:MAX_TEXT],
                                 "owner": _no_phones((m.group(4) or "").strip())[:60]})
        except OSError:
            pass
    owed.sort(key=lambda o: o["due"])
    out["owed"] = owed[:50]
    return out


def sync_instagram(root: Path) -> dict:
    out: dict = {"available": False}
    queue = root / "queue.json"
    if not queue.is_file():
        return out
    out["available"] = True
    posted = scheduled = posted_7d = posted_month = 0
    last = ""
    week_ago = datetime.now() - timedelta(days=7)
    month = date.today().strftime("%Y-%m")
    try:
        items = json.loads(queue.read_text())
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            st = str(it.get("status") or "").lower()
            at = str(it.get("at") or "")
            if st == "posted":
                posted += 1
                if at[:7] == month:
                    posted_month += 1
                try:
                    if datetime.fromisoformat(at[:19]) >= week_ago:
                        posted_7d += 1
                except ValueError:
                    pass
                last = max(last, at[:19])
            elif st in ("scheduled", "queued", "pending", "ready"):
                scheduled += 1
    except (OSError, ValueError):
        pass
    waiting = 0
    inbox = root / "data" / "inbox.json"
    try:
        convs = json.loads(inbox.read_text())
        for c in convs if isinstance(convs, list) else []:
            if isinstance(c, dict) and c.get("can_reply") and not c.get("last_from_me"):
                waiting += 1
    except (OSError, ValueError):
        pass
    out.update({"posted_total": posted, "posted_7d": posted_7d, "posted_month": posted_month,
                "scheduled": scheduled, "dms_waiting": waiting, "last_post_at": last})
    return out


# ---------------------------------------------------------------------------
# Claude session digests: what was worked on, per business, read-only
# ---------------------------------------------------------------------------

# Project folders whose Claude sessions belong to a business. Relative to
# the home folder; Claude names each history folder after the session's
# working directory with every non-alphanumeric character turned into "-".
SESSION_FOLDERS = {
    "faro": ["Desktop/Faro Studio", "Desktop/thewelcomelink", "Desktop/tierra-en-armonia"],
    "sacred": ["Desktop/sacredjourneysretreats.com"],
    "brand": ["projects/trevor-instagram"],
}
# Sessions started without a project folder are filed by their title.
_TITLE_WORDS = {
    "faro": re.compile(r"\b(faro|welcome link|villa|tierra)\b", re.I),
    "sacred": re.compile(r"\b(sacred|retreats?)\b", re.I),
    "brand": re.compile(r"\b(instagram|reels?|tiktok|personal brand)\b", re.I),
}
SESSION_DAYS = 7
SESSIONS_PER_BUSINESS = 6
_TAIL_BYTES = 1_500_000


def claude_projects_dir() -> Path:
    return Path(os.path.expanduser(os.getenv("JARVIS_CLAUDE_PROJECTS", "~/.claude/projects")))


def _history_folder_name(path: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def _clip(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def read_session_digest(path: Path) -> Optional[dict]:
    """Title, last activity and the latest recap of one transcript, read
    from its tail only: transcripts run to many megabytes."""
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > _TAIL_BYTES:
                fh.seek(size - _TAIL_BYTES)
                fh.readline()                      # drop the partial line
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    title = recap = last_text = last_at = ""
    for line in reversed(lines):
        if title and recap and last_at:
            break
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        kind = d.get("type")
        if kind == "custom-title" and not title:
            title = str(d.get("customTitle") or "")
        elif kind == "ai-title" and not title:
            title = str(d.get("aiTitle") or d.get("title") or "")
        elif kind == "assistant":
            if not last_at:
                last_at = str(d.get("timestamp") or "")
            content = (d.get("message") or {}).get("content") or []
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict):
                    continue
                if (not recap and block.get("type") == "tool_use"
                        and str(block.get("name", "")).endswith("wrap_up")):
                    recap = str((block.get("input") or {}).get("recap") or "")
                elif not last_text and block.get("type") == "text" and block.get("text"):
                    last_text = str(block["text"])
    if not last_at:
        return None
    return {"id": path.stem[:8], "title": _no_phones(_clip(title or "Untitled session", 80)),
            "last_at": last_at[:19], "recap": _no_phones(_clip(recap or last_text, 300))}


def sync_sessions(root: Path, home: Optional[Path] = None) -> dict:
    home = home or Path.home()
    out: dict = {"available": root.is_dir()}
    if not out["available"]:
        return out
    cutoff = time.time() - SESSION_DAYS * 86400
    owner: dict = {}
    for bid, folders in SESSION_FOLDERS.items():
        for f in folders:
            owner[_history_folder_name(home / f)] = bid
    per: dict = {bid: [] for bid in BUSINESS_IDS}
    since = datetime.fromtimestamp(cutoff, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    scratch = _history_folder_name(home / "Library/Application Support/Claude/scratch-workspaces")
    try:
        dirs = [d for d in root.iterdir() if d.is_dir()]
    except OSError:
        return out
    for d in dirs:
        bid = owner.get(d.name)
        if bid is None and not d.name.startswith(scratch):
            continue
        try:
            files = [p for p in d.glob("*.jsonl") if p.stat().st_mtime >= cutoff]
        except OSError:
            continue
        for p in files:
            dig = read_session_digest(p)
            if not dig or dig["last_at"] < since:
                continue
            target = bid
            if target is None:
                hits = [b for b, rx in _TITLE_WORDS.items() if rx.search(dig["title"])]
                if len(hits) != 1:
                    continue
                target = hits[0]
            per[target].append(dig)
    for bid in per:
        per[bid].sort(key=lambda x: x["last_at"], reverse=True)
        per[bid] = per[bid][:SESSIONS_PER_BUSINESS]
    out["by_business"] = per
    return out


def sync() -> dict:
    result = {
        "synced_at": _now_iso(),
        "faro": sync_faro(faro_ops_dir()),
        "brand": sync_instagram(instagram_dir()),
        "sessions": sync_sessions(claude_projects_dir()),
    }
    with _lock:
        _write_json(sync_path(), result)
    return result


def sync_if_stale(max_age: float = SYNC_EVERY_SEC) -> dict:
    s = load_sync()
    try:
        age = time.time() - datetime.fromisoformat(s.get("synced_at", "")).timestamp()
    except ValueError:
        age = max_age + 1
    return sync() if age > max_age else s


# ---------------------------------------------------------------------------
# Snapshot and stats
# ---------------------------------------------------------------------------

def _usd(amount, currency) -> float:
    try:
        a = float(amount or 0)
    except (TypeError, ValueError):
        return 0.0
    return a / mxn_per_usd() if currency == "MXN" else a


def _goal_current(goal: dict, sync_data: dict, board: dict) -> float:
    auto = goal.get("auto")
    if auto == "faro_won":
        won_clients = sum(1 for c in board["clients"]
                          if c.get("business") == "faro" and c.get("stage") in ("active", "done"))
        csv_won = (sync_data.get("faro") or {}).get("pipeline", {}).get("won", 0)
        return max(won_clients, csv_won)
    if auto == "brand_posted_month":
        return (sync_data.get("brand") or {}).get("posted_month", 0)
    return goal.get("current") or 0


def compute_stats(board: dict, sync_data: dict) -> dict:
    month = date.today().strftime("%Y-%m")
    today = date.today().isoformat()
    per: dict = {}
    for bid in BUSINESS_IDS + ["all"]:
        def mine(x):
            return bid == "all" or x.get("business") == bid
        money = [m for m in board["money"] if mine(m)]
        tasks = [t for t in board["tasks"] if mine(t)]
        clients = [c for c in board["clients"] if mine(c)]
        per[bid] = {
            "revenue_month": round(sum(_usd(m.get("amount"), m.get("currency"))
                                       for m in money if m.get("type") == "income"
                                       and str(m.get("date", ""))[:7] == month)),
            "owed": round(sum(_usd(m.get("amount"), m.get("currency"))
                              for m in money if m.get("type") == "owed")),
            "spend_month": round(sum(_usd(m.get("amount"), m.get("currency"))
                                     for m in money if m.get("type") == "spend"
                                     and str(m.get("date", ""))[:7] == month)),
            "active_clients": sum(1 for c in clients if c.get("stage") == "active"),
            "open_tasks": sum(1 for t in tasks if t.get("status") != "done"),
            "done_today": sum(1 for t in tasks if t.get("status") == "done"
                              and str(t.get("done_at", ""))[:10] == today),
            "done_month": sum(1 for t in tasks if t.get("status") == "done"
                              and str(t.get("done_at", ""))[:7] == month),
            "overdue": sum(1 for t in tasks if t.get("status") != "done"
                           and t.get("due") and t["due"] < today),
        }
    goals = []
    for g in board["goals"]:
        g2 = dict(g)
        g2["current"] = _goal_current(g, sync_data, board)
        tgt = g2.get("target") or 0
        g2["progress"] = round(min(1.0, (g2["current"] or 0) / tgt), 3) if tgt else 0
        goals.append(g2)
    return {"per": per, "goals": goals}


def snapshot() -> dict:
    board = load_board()
    s = load_sync()
    stats = compute_stats(board, s)
    return {"board": board, "sync": s, "stats": stats,
            "mxn_per_usd": mxn_per_usd(), "generated_at": _now_iso()}


def spoken_status(business: str = "") -> str:
    """A compact plain-text summary the brain turns into speech."""
    snap = snapshot()
    board, s, stats = snap["board"], snap["sync"], snap["stats"]
    bids = [normalize_business(business)] if business else BUSINESS_IDS
    today = date.today().isoformat()
    lines = []
    for bid in bids:
        name = next(b["name"] for b in BUSINESSES if b["id"] == bid)
        p = stats["per"][bid]
        parts = [f"{name}:"]
        for g in stats["goals"]:
            if g.get("business") == bid:
                parts.append(f"goal '{g.get('title')}' at {g['current']} of {g.get('target')}"
                             + (f", due {g['due']}" if g.get("due") else "") + ";")
        parts.append(f"revenue this month ${p['revenue_month']} USD, owed ${p['owed']},"
                     f" spend ${p['spend_month']}; {p['active_clients']} active clients;"
                     f" {p['open_tasks']} open tasks ({p['overdue']} overdue),"
                     f" {p['done_today']} done today.")
        if bid == "faro" and (s.get("faro") or {}).get("available"):
            f = s["faro"]
            pl = f.get("pipeline", {})
            parts.append(f"Lead pipeline: {pl.get('new', 0)} new, {pl.get('contacted', 0)} contacted,"
                         f" {pl.get('replied', 0)} replied, {pl.get('won', 0)} won, {pl.get('lost', 0)} lost.")
            daily = f.get("outreach_daily", {})
            if today in daily:
                parts.append(f"Today: {daily[today]['sent']} messages sent, {daily[today]['replies']} replies.")
            due = [o for o in f.get("owed", []) if o["due"] <= today]
            if due:
                parts.append("Promises due: " + "; ".join(f"{o['who']}: {o['what']} ({o['due']})"
                                                          for o in due[:5]) + ".")
        if bid == "brand" and (s.get("brand") or {}).get("available"):
            b = s["brand"]
            parts.append(f"Instagram: {b.get('posted_7d', 0)} posts in the last 7 days,"
                         f" {b.get('scheduled', 0)} scheduled, {b.get('dms_waiting', 0)} DMs waiting.")
        work = ((s.get("sessions") or {}).get("by_business") or {}).get(bid) or []
        if work:
            parts.append("Recent Claude sessions: " + " | ".join(
                f"{w['title']} (last active {w['last_at'][:16].replace('T', ' ')} UTC): {w['recap']}"
                for w in work[:3]))
        open_tasks = [t for t in board["tasks"] if t.get("business") == bid and t.get("status") != "done"]
        open_tasks.sort(key=lambda t: (PRIORITIES.index(t.get("priority", "normal")) * -1,
                                       t.get("due") or "9999"))
        if open_tasks:
            parts.append("Open tasks: " + "; ".join(
                f"{t['title']} ({t.get('status')}, {t.get('owner')}"
                + (f", due {t['due']}" if t.get("due") else "") + ")" for t in open_tasks[:6]) + ".")
        clients = [c for c in board["clients"] if c.get("business") == bid and c.get("stage") not in ("done", "lost")]
        if clients:
            parts.append("Clients: " + "; ".join(
                f"{c['title']} ({c.get('stage')}"
                + (f", next: {c['next_step']}" if c.get("next_step") else "") + ")" for c in clients[:6]) + ".")
        lines.append(" ".join(parts))
    if s.get("synced_at"):
        lines.append(f"(Synced from project files at {s['synced_at']}.)")
    return "\n".join(lines)
