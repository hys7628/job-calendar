"""공고 저장, 중복 및 변경 판정, 같은 공고 묶기, 알림 기록."""

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

# 이름, 도메인, 수집 방식, URL에서 공고 ID를 찾는 규칙
SOURCES = {
    "jasoseol": ("자소설닷컴", "jasoseol.com", "manual", r"/recruit/(\d+)"),
    "saramin": ("사람인", "saramin.co.kr", "mail", r"[?&]rec_idx=(\d+)"),
    "jobkorea": ("잡코리아", "jobkorea.co.kr", "mail", r"/Recruit/GI_Read/(\d+)"),
    "peoplenjob": ("피플앤잡", "peoplenjob.com", "manual", r"/(?:custom-)?jobs/(\d+)"),
}
FLAGS = ("starred", "hidden", "applied")

SCHEMA = """
CREATE TABLE IF NOT EXISTS postings (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('manual', 'auto')),
    url TEXT NOT NULL,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    roles TEXT NOT NULL,
    needs_review INTEGER NOT NULL DEFAULT 0,
    career TEXT,
    region TEXT,
    posted_on TEXT,
    starts_on TEXT,
    close_type TEXT NOT NULL,
    deadline_on TEXT,             -- 한국 날짜
    deadline_at TEXT,             -- 마감 시각을 알 때만, UTC
    closed_at TEXT,               -- 마감일 전에 닫힌 것을 확인한 시각, UTC
    starred INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0,
    applied INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    deleted_at TEXT,
    UNIQUE (source, external_id)
);
CREATE TABLE IF NOT EXISTS source_status (
    source TEXT PRIMARY KEY,
    last_success_at TEXT,
    last_error TEXT,
    last_error_at TEXT
);
-- 알릴 일. posting_id가 없으면 사이트 전체에 관한 일(초기 수집, 수집 실패)이다.
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    posting_id INTEGER,
    kind TEXT NOT NULL CHECK (kind IN ('new', 'deadline', 'title', 'closed', 'initial', 'failure')),
    detail TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deliveries (
    event_id INTEGER NOT NULL,
    channel TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    PRIMARY KEY (event_id, channel)
);
-- 공고를 뽑은 메일. 같은 메일을 다시 읽어 예전 값으로 되돌리는 일을 막는다.
CREATE TABLE IF NOT EXISTS mails (
    key TEXT PRIMARY KEY,
    processed_at TEXT NOT NULL
);
"""


def default_path() -> Path:
    return Path(os.environ.get("JOBS_DB", Path(__file__).resolve().parent.parent / "data" / "jobs.db"))


class Duplicate(Exception):
    def __init__(self, posting_id: int):
        self.posting_id = posting_id


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def source_for_url(url: str) -> str | None:
    host = (urlsplit(url).hostname or "").lower()
    for key, (_, domain, _, _) in SOURCES.items():
        if host == domain or host.endswith("." + domain):
            return key
    return None


def external_id(source: str, url: str) -> str:
    if source_for_url(url) == source:
        match = re.search(SOURCES[source][3], url, re.IGNORECASE)
        if match:
            return match.group(1)
    parts = urlsplit(url)
    query = sorted(
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_")
    )
    return urlunsplit(
        ("https", parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), "")
    )


def deadline_utc(day: str | None, time: str | None) -> str | None:
    """한국 날짜와 시각을 UTC로 바꾼다. 시각을 모르면 추측하지 않고 비워 둔다."""
    if not day or not time:
        return None
    local = datetime.fromisoformat(f"{day}T{time}").replace(tzinfo=KST)
    return local.astimezone(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def add_manual(self, data: dict) -> int:
        now = utc_now()
        row = self._columns(data) | {
            "origin": "manual", "first_seen_at": now, "last_seen_at": now,
        }
        with self._db() as db:
            self._clear_slot(db, row["source"], row["external_id"])
            names = ", ".join(row)
            marks = ", ".join(f":{name}" for name in row)
            return db.execute(f"INSERT INTO postings ({names}) VALUES ({marks})", row).lastrowid

    def update_manual(self, posting_id: int, data: dict) -> bool:
        """직접 추가한 공고만 고친다. 대상이 없으면 False."""
        row = self._columns(data) | {"last_seen_at": utc_now()}
        with self._db() as db:
            if not self._manual_exists(db, posting_id):
                return False
            self._clear_slot(db, row["source"], row["external_id"], keep=posting_id)
            sets = ", ".join(f"{name} = :{name}" for name in row)
            db.execute(f"UPDATE postings SET {sets} WHERE id = :id", row | {"id": posting_id})
            return True

    def set_deleted(self, posting_id: int, deleted: bool) -> bool:
        with self._db() as db:
            changed = db.execute(
                "UPDATE postings SET deleted_at = ? WHERE id = ? AND origin = 'manual'",
                (utc_now() if deleted else None, posting_id),
            )
            return changed.rowcount > 0

    def set_flags(self, posting_id: int, flags: dict[str, bool]) -> bool:
        """관심·숨기기·지원 완료는 함께 묶인 공고에 모두 적용한다."""
        group = next(
            (g for g in self.groups() if any(link["id"] == posting_id for link in g["links"])), None
        )
        if not group:
            return False
        values = {name: int(value) for name, value in flags.items() if name in FLAGS}
        if values:
            sets = ", ".join(f"{name} = :{name}" for name in values)
            with self._db() as db:
                for link in group["links"]:
                    db.execute(f"UPDATE postings SET {sets} WHERE id = :id", values | {"id": link["id"]})
        return True

    def groups(self) -> list[dict]:
        """여러 사이트의 같은 공고를 하나로 묶어 돌려준다."""
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM postings WHERE deleted_at IS NULL "
                "ORDER BY deadline_on IS NULL, deadline_on, company, id"
            ).fetchall()
        groups: dict[tuple, list[dict]] = {}
        for row in rows:
            posting = self._public(row)
            key = self._group_key(posting)
            members = groups.setdefault(key, [])
            # 같은 사이트에 따로 올라온 공고는 서로 다른 공고로 본다.
            if any(m["source"] == posting["source"] for m in members):
                groups[(*key, posting["id"])] = [posting]
            else:
                members.append(posting)
        return [self._merge(members) for members in groups.values()]

    def apply_collected(self, source: str, items: list[dict]) -> None:
        """성공한 수집 결과를 반영하고 알릴 일을 기록한다.

        items에 없는 기존 공고는 건드리지 않는다. 마감은 closed가 True인 공고만 처리한다.
        """
        now = utc_now()
        with self._db() as db:
            status = db.execute(
                "SELECT last_success_at FROM source_status WHERE source = ?", (source,)
            ).fetchone()
            first_run = status is None or status["last_success_at"] is None
            added = 0
            for item in items:
                added += self._apply_item(db, source, item, now, quiet=first_run)
            if first_run and added:
                self._event(db, source, None, "initial", str(added), now)
            db.execute(
                "INSERT INTO source_status (source, last_success_at) VALUES (?, ?) "
                "ON CONFLICT (source) DO UPDATE SET last_success_at = excluded.last_success_at, "
                "last_error = NULL, last_error_at = NULL",
                (source, now),
            )

    def unseen_mails(self, keys: list[str]) -> set[str]:
        with self._db() as db:
            seen = {row["key"] for row in db.execute("SELECT key FROM mails")}
        return set(keys) - seen

    def mark_mails(self, keys: list[str]) -> None:
        with self._db() as db:
            db.executemany("INSERT OR IGNORE INTO mails VALUES (?, ?)", [(key, utc_now()) for key in keys])

    def touch_success(self, source: str) -> None:
        """새 공고가 없어도 확인에 성공한 시각을 남긴다. 초기 수집 전이면 두지 않는다."""
        with self._db() as db:
            db.execute(
                "UPDATE source_status SET last_success_at = ?, last_error = NULL, last_error_at = NULL "
                "WHERE source = ? AND last_success_at IS NOT NULL",
                (utc_now(), source),
            )

    def record_failure(self, source: str, error: str) -> None:
        """수집 실패를 기록한다. 연속 실패는 처음 한 번만 알린다."""
        now = utc_now()
        with self._db() as db:
            status = db.execute(
                "SELECT last_error FROM source_status WHERE source = ?", (source,)
            ).fetchone()
            if status is None or status["last_error"] is None:
                self._event(db, source, None, "failure", error, now)
            db.execute(
                "INSERT INTO source_status (source, last_error, last_error_at) VALUES (?, ?, ?) "
                "ON CONFLICT (source) DO UPDATE SET last_error = excluded.last_error, "
                "last_error_at = excluded.last_error_at",
                (source, error, now),
            )

    def pending_events(self, channel: str) -> list[dict]:
        """이 채널로 아직 보내지 않은 일. 하루가 지난 것은 늦은 소식이라 보내지 않는다."""
        since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
        with self._db() as db:
            rows = db.execute(
                "SELECT e.id, e.source, e.kind, e.detail, p.company, p.title, p.deadline_on, p.url "
                "FROM events e LEFT JOIN postings p ON p.id = e.posting_id "
                "WHERE e.created_at >= ? "
                "AND (e.posting_id IS NULL OR (p.id IS NOT NULL AND p.deleted_at IS NULL)) "
                "AND NOT EXISTS (SELECT 1 FROM deliveries d WHERE d.event_id = e.id AND d.channel = ?) "
                "ORDER BY e.id",
                (since, channel),
            ).fetchall()
        return [dict(row) | {"source_name": SOURCES[row["source"]][0]} for row in rows]

    def mark_sent(self, channel: str, event_ids: list[int]) -> None:
        now = utc_now()
        with self._db() as db:
            db.executemany(
                "INSERT OR IGNORE INTO deliveries VALUES (?, ?, ?)",
                [(event_id, channel, now) for event_id in event_ids],
            )

    def _apply_item(self, db, source: str, item: dict, now: str, quiet: bool) -> bool:
        """공고 하나를 반영한다. 달력에 보이는 공고를 새로 추가했으면 True.

        item의 hidden은 처음 넣을 때만 쓴다. 사용자가 숨김을 풀면 그대로 둔다.
        """
        row = self._columns(item | {"source": source}) | {
            "needs_review": int(item.get("needs_review", False)),
            "posted_on": item.get("posted_on"), "starts_on": item.get("starts_on"),
            "origin": "auto", "last_seen_at": now,
        }
        if item.get("external_id"):
            row["external_id"] = item["external_id"]
        old = db.execute(
            "SELECT * FROM postings WHERE source = ? AND external_id = ?", (source, row["external_id"])
        ).fetchone()

        if old is None:
            known = self._known_elsewhere(db, row)
            # 이미 달력에 있는 같은 공고가 있으면 그 공고의 숨김 상태를 따른다.
            hidden = bool(known["hidden"] if known else item.get("hidden"))
            row |= {"first_seen_at": now, "closed_at": now if item.get("closed") else None, "hidden": int(hidden)}
            names = ", ".join(row)
            marks = ", ".join(f":{name}" for name in row)
            new_id = db.execute(f"INSERT INTO postings ({names}) VALUES ({marks})", row).lastrowid
            if not (quiet or known or hidden or item.get("closed")):
                self._event(db, source, new_id, "new", None, now)
            return not hidden

        if old["deleted_at"]:
            return False  # 사용자가 지운 공고는 되살리지 않는다.

        # 메일처럼 일부 정보만 있는 수집이 이미 아는 값을 지우지 않게 한다.
        for name in ("career", "region", "posted_on", "starts_on"):
            row[name] = row[name] or old[name]
        if row["close_type"] == "unknown":
            row |= {name: old[name] for name in ("close_type", "deadline_on", "deadline_at")}
        elif item.get("approximate") and self._next_to(row["deadline_on"], old["deadline_on"]):
            row |= {name: old[name] for name in ("close_type", "deadline_on", "deadline_at")}
        elif row["deadline_on"] == old["deadline_on"]:
            row["deadline_at"] = row["deadline_at"] or old["deadline_at"]

        was_manual = old["origin"] == "manual"
        if was_manual:
            row["roles"], row["needs_review"] = old["roles"], 0  # 사용자가 고른 직무를 지킨다.
        row["closed_at"] = (old["closed_at"] or now) if item.get("closed") else None
        # 숨긴 공고는 알리지 않는다. 사용자가 적은 제목과 다른 것은 변경이 아니다.
        if not (quiet or old["hidden"]):
            if self._deadline_changed(old, row):
                self._event(db, source, old["id"], "deadline", old["deadline_on"], now)
            if old["title"] != row["title"] and not was_manual:
                self._event(db, source, old["id"], "title", old["title"], now)
            if row["closed_at"] and not old["closed_at"] and not self._deadline_passed(old):
                self._event(db, source, old["id"], "closed", None, now)
        sets = ", ".join(f"{name} = :{name}" for name in row)
        db.execute(f"UPDATE postings SET {sets} WHERE id = :id", row | {"id": old["id"]})
        return False

    @staticmethod
    def _event(db, source: str, posting_id: int | None, kind: str, detail: str | None, now: str) -> None:
        db.execute(
            "INSERT INTO events (source, posting_id, kind, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (source, posting_id, kind, detail, now),
        )

    def _known_elsewhere(self, db, row: dict) -> dict | None:
        """다른 사이트에서 이미 등록된 같은 공고를 찾는다."""
        if not row["deadline_on"]:
            return None
        key = self._group_key(row)
        others = db.execute(
            "SELECT id, company, title, deadline_on, hidden FROM postings "
            "WHERE deadline_on = ? AND source != ? AND deleted_at IS NULL",
            (row["deadline_on"], row["source"]),
        )
        return next((dict(other) for other in others if self._group_key(dict(other)) == key), None)

    @staticmethod
    def _next_to(first: str | None, second: str | None) -> bool:
        """하루 이내 차이인지 본다. 남은 날로 계산한 마감일이 정확한 날짜를 덮어쓰지 않게 한다."""
        return bool(first and second) and abs((date.fromisoformat(first) - date.fromisoformat(second)).days) <= 1

    @staticmethod
    def _deadline_changed(old, new: dict) -> bool:
        if (old["close_type"], old["deadline_on"]) != (new["close_type"], new["deadline_on"]):
            return True
        # 시각을 새로 알게 되거나 모르게 된 것은 변경으로 보지 않는다.
        return bool(old["deadline_at"] and new["deadline_at"] and old["deadline_at"] != new["deadline_at"])

    @staticmethod
    def _deadline_passed(row) -> bool:
        if row["deadline_at"]:
            return row["deadline_at"] <= utc_now()
        return bool(row["deadline_on"]) and row["deadline_on"] < datetime.now(KST).date().isoformat()

    def source_statuses(self) -> list[dict]:
        with self._db() as db:
            saved = {row["source"]: dict(row) for row in db.execute("SELECT * FROM source_status")}
        return [
            {
                "source": key, "name": name, "mode": mode,
                "last_success_at": saved.get(key, {}).get("last_success_at"),
                "last_error": saved.get(key, {}).get("last_error"),
            }
            for key, (name, _, mode, _) in SOURCES.items()
        ]

    @staticmethod
    def _columns(data: dict) -> dict:
        return {
            "source": data["source"],
            "external_id": external_id(data["source"], data["url"]),
            "url": data["url"],
            "company": data["company"],
            "title": data["title"],
            "roles": json.dumps(data["roles"], ensure_ascii=False),
            "career": data.get("career"),
            "region": data.get("region"),
            "close_type": data["close_type"],
            "deadline_on": data.get("deadline_on"),
            "deadline_at": deadline_utc(data.get("deadline_on"), data.get("deadline_time")),
        }

    @staticmethod
    def _manual_exists(db, posting_id: int) -> bool:
        return db.execute(
            "SELECT 1 FROM postings WHERE id = ? AND origin = 'manual' AND deleted_at IS NULL",
            (posting_id,),
        ).fetchone() is not None

    @staticmethod
    def _clear_slot(db, source: str, ext_id: str, keep: int | None = None) -> None:
        """이미 있으면 Duplicate를 내고, 삭제된 공고가 차지한 자리면 비운다."""
        row = db.execute(
            "SELECT id, deleted_at FROM postings WHERE source = ? AND external_id = ?",
            (source, ext_id),
        ).fetchone()
        if row is None or row["id"] == keep:
            return
        if row["deleted_at"] is None:
            raise Duplicate(row["id"])
        db.execute("DELETE FROM postings WHERE id = ?", (row["id"],))

    @staticmethod
    def _group_key(posting: dict) -> tuple:
        if not posting["deadline_on"]:
            return ("single", posting["id"])
        squash = lambda text: re.sub(r"\s+", "", text).casefold()
        company = re.sub(r"\(주\)|㈜|주식회사", "", posting["company"])
        return (squash(company), squash(posting["title"]), posting["deadline_on"])

    @staticmethod
    def _merge(members: list[dict]) -> dict:
        merged = dict(members[0])
        merged["roles"] = [r for r in ("구매", "SCM", "해외영업") if any(r in m["roles"] for m in members)]
        for name in ("career", "region", "deadline_time"):
            merged[name] = next((m[name] for m in members if m[name]), None)
        for name in FLAGS:
            merged[name] = any(m[name] for m in members)
        merged["links"] = members
        return merged

    @staticmethod
    def _public(row: sqlite3.Row) -> dict:
        posting = dict(row)
        posting["roles"] = json.loads(posting["roles"])
        for name in (*FLAGS, "needs_review"):
            posting[name] = bool(posting[name])
        at = posting.pop("deadline_at")
        posting["deadline_time"] = (
            datetime.fromisoformat(at).astimezone(KST).strftime("%H:%M") if at else None
        )
        posting["source_name"] = SOURCES[posting["source"]][0]
        del posting["deleted_at"]
        return posting
