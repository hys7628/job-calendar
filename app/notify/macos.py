"""맥북 알림. 시험 발송: .venv/bin/python -m app.notify.macos"""

import subprocess

# 공고 제목은 외부 글이므로 스크립트에 이어 붙이지 않고 인자로 넘긴다.
SCRIPT = """on run argv
display notification (item 2 of argv) with title (item 1 of argv) sound name "Glass"
end run"""


def send(title: str, body: str) -> None:
    subprocess.run(
        ["/usr/bin/osascript", "-e", SCRIPT, title, body],
        check=True, capture_output=True, text=True, timeout=15,
    )


if __name__ == "__main__":
    send("채용공고 달력", "시험 알림입니다. 이 알림이 보이면 맥북 알림이 준비된 것입니다.")
    print("시험 알림을 보냈습니다. 보이지 않으면 집중 모드(방해금지)가 켜져 있는지,")
    print("시스템 설정 > 알림에서 '스크립트 편집기'가 허용되어 있는지 확인해 주세요.")
