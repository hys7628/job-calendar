"""Gmail 알림. 시험 발송: .venv/bin/python -m app.notify.gmail"""

import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv

ENV_PATH = Path(__file__).resolve().parents[2] / ".env"


class NotConfigured(Exception):
    pass


def send(title: str, body: str) -> None:
    """내 Gmail에서 ALERT_EMAIL_TO로 보낸다. 비어 있으면 나에게 보낸다."""
    load_dotenv(ENV_PATH)
    address = os.environ.get("GMAIL_ADDRESS", "").strip()
    password = "".join(os.environ.get("GMAIL_APP_PASSWORD", "").split())  # 구글은 네 글자씩 띄어 보여준다.
    if not address or not password:
        raise NotConfigured(".env에 GMAIL_ADDRESS와 GMAIL_APP_PASSWORD를 입력해 주세요.")

    message = EmailMessage()
    message["Subject"] = f"[채용공고 달력] {title}"
    message["From"] = address
    message["To"] = os.environ.get("ALERT_EMAIL_TO", "").strip() or address
    message.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=20) as smtp:
        smtp.login(address, password)
        smtp.send_message(message)


if __name__ == "__main__":
    try:
        send("시험 메일", "이 메일이 보이면 Gmail 알림이 준비된 것입니다.")
    except NotConfigured as error:
        raise SystemExit(str(error))
    except smtplib.SMTPAuthenticationError:
        raise SystemExit("구글이 로그인을 거부했습니다. Gmail 주소와 앱 비밀번호를 확인해 주세요.")
    to = "ALERT_EMAIL_TO에 적은 주소" if os.environ.get("ALERT_EMAIL_TO", "").strip() else "내 Gmail"
    print(f"시험 메일을 {to}로 보냈습니다. 받은편지함과 휴대폰 알림을 확인해 주세요.")
