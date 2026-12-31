"""채용 사이트가 보낸 공고 알림 메일을 읽는다.

정해 둔 메일함(기본 '채용알림')만 읽기 전용으로 열고, 그 안에서도 채용 사이트가 보낸 메일만 가져온다.
메일을 지우거나 읽음으로 바꾸지 않는다.
확인: .venv/bin/python -m app.sources.mailbox
"""

import base64
import email
import email.policy
import hashlib
import imaplib
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from dotenv import load_dotenv

from ..store import SOURCES

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "data" / "mail-samples"
SERVERS = {"gmail.com": "imap.gmail.com", "naver.com": "imap.naver.com"}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
DAYS = 14


class MailboxError(Exception):
    """사용자에게 그대로 보여줄 수 있는 오류."""


@dataclass(frozen=True)
class Settings:
    address: str
    password: str
    folder: str

    @property
    def server(self) -> str:
        domain = self.address.rpartition("@")[2].lower()
        if domain not in SERVERS:
            raise MailboxError("네이버 메일과 Gmail만 읽을 수 있습니다. MAILBOX_ADDRESS를 확인해 주세요.")
        return SERVERS[domain]


def settings() -> Settings:
    load_dotenv(ROOT / ".env")
    address = os.environ.get("MAILBOX_ADDRESS", "").strip()
    password = "".join(os.environ.get("MAILBOX_APP_PASSWORD", "").split())
    if not address or not password:
        raise MailboxError(".env에 MAILBOX_ADDRESS와 MAILBOX_APP_PASSWORD를 입력해 주세요.")
    return Settings(address, password, os.environ.get("MAILBOX_FOLDER", "").strip() or "채용알림")


def encode_folder(name: str) -> str:
    """한글 메일함 이름을 IMAP 표기(modified UTF-7)로 바꾼다."""
    def encode(match: re.Match) -> str:
        if match.group() == "&":
            return "&-"
        data = base64.b64encode(match.group().encode("utf-16-be")).decode().rstrip("=")
        return f"&{data.replace('/', ',')}-"

    return re.sub(r"&|[^\x20-\x7e]+", encode, name)


def source_of(message: EmailMessage) -> str | None:
    domain = parseaddr(str(message["From"] or ""))[1].rpartition("@")[2].lower()
    for key, (_, site, _, _) in SOURCES.items():
        if domain == site or domain.endswith("." + site):
            return key
    return None


def key(message: EmailMessage) -> str:
    """같은 메일을 두 번 처리하지 않도록 구분하는 값."""
    identity = message["Message-ID"] or f"{message['From']}|{message['Date']}|{message['Subject']}"
    return hashlib.sha256(str(identity).strip().encode()).hexdigest()


def sent_at(message: EmailMessage) -> datetime:
    try:
        sent = parsedate_to_datetime(str(message["Date"]))
    except ValueError:
        sent = datetime.min
    return sent if sent.tzinfo else sent.replace(tzinfo=timezone.utc)


def fetch(config: Settings) -> list[tuple[str, EmailMessage]]:
    """최근 메일 중 채용 사이트가 보낸 것을 (사이트, 메일)로 돌려준다."""
    try:
        with imaplib.IMAP4_SSL(config.server, timeout=30) as box:
            try:
                box.login(config.address, config.password)
            except imaplib.IMAP4.error:
                raise MailboxError("메일 로그인이 거부됐습니다. 앱 비밀번호와 IMAP 사용 설정을 확인해 주세요.") from None
            folder = encode_folder(config.folder).replace("\\", "\\\\").replace('"', '\\"')
            status, _ = box.select(f'"{folder}"', readonly=True)
            if status != "OK":
                raise MailboxError(f"'{config.folder}' 메일함을 찾을 수 없습니다.")
            since = date.today() - timedelta(days=DAYS)
            when = f"{since.day:02d}-{MONTHS[since.month - 1]}-{since.year}"
            found = []
            for _, site, _, _ in SOURCES.values():
                _, data = box.search(None, "SINCE", when, "FROM", f'"{site}"')
                for number in (data[0] or b"").split():
                    _, parts = box.fetch(number, "(BODY.PEEK[])")
                    raw = next(part[1] for part in parts if isinstance(part, tuple))
                    message = email.message_from_bytes(raw, policy=email.policy.default)
                    source = source_of(message)
                    if source:
                        found.append((source, message))
            return found
    except OSError:
        raise MailboxError("메일 서버에 연결할 수 없습니다. 인터넷 연결을 확인해 주세요.") from None


def save_samples(mails: list[tuple[str, EmailMessage]]) -> None:
    """메일 형식을 분석할 수 있도록 내 맥북에만 저장한다(git 제외)."""
    SAMPLES.mkdir(parents=True, exist_ok=True)
    SAMPLES.chmod(0o700)
    for index, (source, message) in enumerate(mails, 1):
        path = SAMPLES / f"{source}-{index}.eml"
        path.write_bytes(message.as_bytes())
        path.chmod(0o600)


if __name__ == "__main__":
    try:
        config = settings()
        mails = fetch(config)
    except MailboxError as error:
        raise SystemExit(str(error))
    print(f"'{config.folder}'에서 최근 {DAYS}일 동안 온 채용 메일 {len(mails)}통을 찾았습니다.")
    for source, message in mails:
        print(f"- {SOURCES[source][0]}: {message['Subject']}")
    if mails:
        save_samples(mails)
        print("메일 형식을 분석할 수 있도록 data/mail-samples에 저장했습니다.")
