"""예약 실행 진입점. launchd가 3시간마다 부른다. 직접 실행: .venv/bin/python -m app.collect

지금은 채용 메일이 도착했는지만 확인해 알린다. 메일에서 공고를 뽑는 기능은 실제 메일 형식을 확인한 뒤 붙인다.
"""

import json
import logging
import os
from pathlib import Path

from .notify import gmail, macos
from .sources import mailbox
from .store import SOURCES

STATE = Path(__file__).resolve().parent.parent / "data" / "mail-state.json"
CHANNELS = {"mac": macos.send, "gmail": gmail.send}
log = logging.getLogger("collect")


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"told": {}, "failing": False}


def _save(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def _tell(channel: str, title: str, body: str) -> bool:
    try:
        CHANNELS[channel](title, body)
        return True
    except Exception as error:
        log.error("%s 알림 실패: %s", channel, type(error).__name__)
        return False


def run(state_path: Path = STATE) -> None:
    state = _load(state_path)
    try:
        mails = mailbox.fetch(mailbox.settings())
    except mailbox.MailboxError as error:
        log.error("메일함 확인 실패: %s", error)
        if not state["failing"]:  # 연속 실패는 처음 한 번만 알린다.
            for channel in CHANNELS:
                _tell(channel, "메일함 확인 실패", str(error))
        state["failing"] = True
        _save(state_path, state)
        return

    state["failing"] = False
    log.info("채용 메일 %d통 확인", len(mails))
    if mails:
        mailbox.save_samples(mails)
    for channel in CHANNELS:
        told = set(state["told"].get(channel, []))
        new = [(source, m) for source, m in mails if str(m["Message-ID"]) not in told]
        if new:
            lines = [f"{SOURCES[source][0]}: {m['Subject']}" for source, m in new]
            if not _tell(channel, f"새 채용 메일 {len(new)}통", "\n".join(lines)):
                continue
        state["told"][channel] = [str(m["Message-ID"]) for _, m in mails]
    _save(state_path, state)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    run()
