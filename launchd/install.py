"""달력 서버와 3시간마다 수집을 macOS에 등록한다. 해제: install.py --remove"""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENTS = Path.home() / "Library" / "LaunchAgents"
LOGS = Path.home() / "Library" / "Logs"
DOMAIN = f"gui/{os.getuid()}"

JOBS = {
    # 로그인하면 켜지고, 꺼지면 다시 켜진다. 127.0.0.1에서만 열린다.
    "local.job-calendar.server": ("app.main", "job-calendar-server.log", {"KeepAlive": True}),
    # 정해 둔 시각에 맥북이 잠자고 있었으면 깨어난 뒤 한 번 실행된다.
    "local.job-calendar.collect": ("app.collect", "job-calendar.log", {
        "StartCalendarInterval": [{"Hour": hour, "Minute": 0} for hour in range(0, 24, 3)],
    }),
}

for label, (module, log, schedule) in JOBS.items():
    target = AGENTS / f"{label}.plist"
    subprocess.run(["launchctl", "bootout", f"{DOMAIN}/{label}"], capture_output=True)
    if "--remove" in sys.argv:
        target.unlink(missing_ok=True)
        print(f"해제: {label}")
        continue
    AGENTS.mkdir(parents=True, exist_ok=True)
    target.write_bytes(plistlib.dumps({
        "Label": label,
        "ProgramArguments": [str(ROOT / ".venv/bin/python"), "-m", module],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "StandardOutPath": str(LOGS / log),
        "StandardErrorPath": str(LOGS / log),
    } | schedule))
    subprocess.run(["launchctl", "bootstrap", DOMAIN, str(target)], check=True)
    print(f"등록: {label}")
