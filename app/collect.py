"""예약 실행 진입점. launchd가 3시간마다 부른다. 직접 실행: .venv/bin/python -m app.collect

채용 메일을 읽어 세 직무의 공고를 달력에 넣고, 새 공고와 변경을 알린다.
아직 형식을 모르는 메일은 분석할 수 있도록 저장하고 도착했다는 사실만 알린다.
"""

import json
import logging
import os
from pathlib import Path

from .classify import Classifier
from .notify import Channel, deliver, gmail, macos
from .parse import career_in_title
from .sources import jobkorea_mail, mailbox, saramin_mail
from .store import SOURCES, Store, default_path

STATE = Path(__file__).resolve().parent.parent / "data" / "mail-state.json"
CHANNELS = {"mac": Channel(macos.send), "gmail": Channel(gmail.send, full=True)}
PARSERS = {"saramin": saramin_mail.parse, "jobkorea": jobkorea_mail.parse}
log = logging.getLogger("collect")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"told": {}, "failing": False}


def _save(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def _tell(name: str, title: str, body: str) -> bool:
    try:
        CHANNELS[name].send(title, body)
        return True
    except Exception as error:
        log.error("%s 알림 실패: %s", name, type(error).__name__)
        return False


def _wanted(posting: dict, classifier: Classifier) -> dict | None:
    result = classifier.classify(posting["title"])
    if not result.roles:
        return None
    career = posting.get("career") or career_in_title(posting["title"])
    return posting | {
        "roles": result.roles, "needs_review": result.needs_review, "career": career,
        "hidden": career == "경력",  # 신입이 지원할 수 없는 공고는 숨긴 채로 넣고 알리지 않는다.
    }


def _store_mails(store: Store, mails: list) -> list:
    """처음 보는 메일의 공고를 저장하고, 형식을 모르는 메일을 돌려준다."""
    classifier = Classifier()
    unseen = store.unseen_mails([mailbox.key(message) for _, message in mails])
    unknown, items, done = [], {}, []
    for source, message in sorted(mails, key=lambda mail: mailbox.sent_at(mail[1])):
        parser = PARSERS.get(source)
        if parser and mailbox.key(message) not in unseen:
            continue
        postings = parser(message) if parser else []
        if not postings:
            unknown.append((source, message))
            continue
        wanted = [item for posting in postings if (item := _wanted(posting, classifier))]
        log.info("%s 메일: 공고 %d건 중 세 직무 %d건", SOURCES[source][0], len(postings), len(wanted))
        items.setdefault(source, []).extend(wanted)
        done.append(mailbox.key(message))
    for source, wanted in items.items():
        store.apply_collected(source, wanted)
    store.mark_mails(done)
    for source in PARSERS:
        store.touch_success(source)
    return unknown


def run(state_path: Path = STATE, store: Store | None = None) -> None:
    store = store or Store(default_path())
    state = _load(state_path)
    try:
        mails = mailbox.fetch(mailbox.settings())
    except mailbox.MailboxError as error:
        log.error("메일함 확인 실패: %s", error)
        if not state["failing"]:  # 연속 실패는 처음 한 번만 알린다.
            for name in CHANNELS:
                _tell(name, "메일함 확인 실패", str(error))
        state["failing"] = True
        _save(state_path, state)
        deliver(store, CHANNELS)
        return

    state["failing"] = False
    log.info("채용 메일 %d통 확인", len(mails))
    unknown = _store_mails(store, mails)
    deliver(store, CHANNELS)

    if unknown:
        mailbox.save_samples(unknown)
    for name in CHANNELS:
        told = set(state["told"].get(name, []))
        new = [(source, m) for source, m in unknown if mailbox.key(m) not in told]
        if new:
            lines = [f"{SOURCES[source][0]}: {m['Subject']}" for source, m in new]
            if not _tell(name, f"형식을 모르는 채용 메일 {len(new)}통", "\n".join(lines)):
                continue
        state["told"][name] = [mailbox.key(m) for _, m in unknown]
    _save(state_path, state)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    run()
