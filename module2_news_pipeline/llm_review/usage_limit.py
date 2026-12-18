"""Claude 구독 사용 한도에 걸렸을 때, 한도가 풀릴 때까지 몇 초 기다릴지 계산한다.

Claude Code CLI는 한도에 걸리면 세션 결과(JSON)의 result에
"You've hit your session limit · resets 11:30pm (UTC)" 같은 문장을 남긴다.
2026-12에는 하루치 검토 하나가 5시간 한도 하나에 다 들어가지 않아, 새벽 검토가
판정이나 검토 도중 자주 멈췄다. 워크플로는 이 문장에서 풀리는 시각을 읽어 그때까지
기다렸다가 실패한 단계만 다시 돌린다.

사용:
  usage_limit.py wait-seconds <세션 결과 JSON>...
    한도에 걸린 세션이 하나라도 있으면 가장 늦게 풀리는 시각까지 기다릴 초(여유 포함)를
    출력하고 0으로 끝난다. 한도 때문에 실패한 세션이 없거나, 풀리는 시각을 읽지 못하면
    아무것도 출력하지 않고 1로 끝난다.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# 풀리는 시각을 분 단위로만 알려 주므로, 조금 늦게 다시 시도한다.
MARGIN_SECONDS = 180

_LIMIT_RE = re.compile(r"(?:hit|reached) your (?:session |usage |weekly )?limit", re.IGNORECASE)
# "resets 11:30pm (UTC)", "resets 3am (Asia/Seoul)", "resets Dec 19, 11am (UTC)"
_RESET_RE = re.compile(
    r"resets\s+(?:(?P<mon>[A-Za-z]{3})[a-z]*\s+(?P<day>\d{1,2}),?\s+(?:at\s+)?)?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>am|pm)"
    r"(?:\s*\((?P<tz>[^)]+)\))?",
    re.IGNORECASE,
)
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def _zone(name: str | None):
    if not name or name.strip().upper() in {"UTC", "GMT"}:
        return timezone.utc
    try:
        return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError):
        return None


def wait_seconds(text: str, now: datetime) -> int | None:
    """한도 문장이면 풀리는 시각까지 기다릴 초(여유 포함), 아니면 None."""
    if not text or not _LIMIT_RE.search(text):
        return None
    m = _RESET_RE.search(text)
    if not m:
        return None
    tz = _zone(m["tz"])
    if tz is None:
        return None
    hour = int(m["hour"]) % 12 + (12 if m["ampm"].lower() == "pm" else 0)
    minute = int(m["minute"] or 0)
    local_now = now.astimezone(tz)
    if m["mon"]:
        month = _MONTHS.get(m["mon"][:3].lower())
        if month is None:
            return None
        reset = local_now.replace(month=month, day=int(m["day"]), hour=hour, minute=minute,
                                  second=0, microsecond=0)
        if reset < local_now - timedelta(days=180):  # 연말에 다음 해 1월을 가리키는 경우
            reset = reset.replace(year=reset.year + 1)
    else:
        reset = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if reset <= local_now:
            reset += timedelta(days=1)
    return max(0, int((reset - local_now).total_seconds())) + MARGIN_SECONDS


def _result_text(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("result") or "")


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] != "wait-seconds":
        print(__doc__, file=sys.stderr)
        return 2
    now = datetime.now(timezone.utc)
    waits = [w for p in argv[1:] if (w := wait_seconds(_result_text(Path(p)), now)) is not None]
    if not waits:
        return 1
    print(max(waits))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
