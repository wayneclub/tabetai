#!/usr/bin/env python3
"""tabetai subscription-calendar feed.

Bookings live in each user's own Muse (JSON), this script renders them
as one subscribable .ics feed. OPTIONAL ADVANCED ONLY (never the default; the default is the .ics
attachment plus Apple/Google buttons on the success card). Only when
the user explicitly asks for subscription sync: publish that single
file to a stable https URL in the user's own storage (Drive/Dropbox/
secret gist, random-token filename, never a public repo); the user
subscribes once via the https link (scheme links such as webcal://
are blocked by the Muse app -- tested 2026-12-21, do not use), and
booking/cancel just updates the feed file in place.

Language policy: code and docs are English. User-facing calendar text
(calendar name, reminder descriptions) comes from the i18n dictionary
below, selected with --lang, which the agent sets from the user's chat
language (zh-TW / en / ja / ko; default en). Event titles, locations,
and descriptions are stored as given at booking time.
"""
import argparse, json
from datetime import datetime, timezone
from pathlib import Path

DATA = Path.home() / "workspace/tabetai-calendar/bookings.json"
DEFAULT_LANG = "en"
I18N = {
    "en": {"calname": "tabetai bookings",
           "alarm_1d": "{title} tomorrow",
           "alarm_2h": "{title} in 2 hours"},
    "zh-TW": {"calname": "tabetai 訂位",
              "alarm_1d": "{title} 明天用餐",
              "alarm_2h": "{title} 2小時後用餐"},
    "zh-CN": {"calname": "tabetai 预订",
              "alarm_1d": "{title} 明天用餐",
              "alarm_2h": "{title} 2小时后用餐"},
    "ja": {"calname": "tabetai 予約",
           "alarm_1d": "{title} 明日",
           "alarm_2h": "{title} 2時間後"},
    "ko": {"calname": "tabetai 예약",
           "alarm_1d": "{title} 내일 식사",
           "alarm_2h": "{title} 2시간 후 식사"},
}

def load():
    if DATA.exists():
        return json.loads(DATA.read_text())
    return {}

def save(d):
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(d, ensure_ascii=False, indent=2))

def esc(s):
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

def fold(line):
    out = []
    while len(line.encode()) > 73:
        cut = 73
        while len(line[:cut].encode()) > 73:
            cut -= 1
        out.append(line[:cut]); line = " " + line[cut:]
    out.append(line)
    return "\r\n".join(out)

def render(d, lang=DEFAULT_LANG):
    t = I18N.get(lang, I18N[DEFAULT_LANG])
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//tabetai//calendar-feed//EN",
             f"X-WR-CALNAME:{esc(t['calname'])}", "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
             "X-PUBLISHED-TTL:PT1H"]
    for bid, b in sorted(d.items(), key=lambda kv: kv[1]["start"]):
        lines += ["BEGIN:VEVENT", f"UID:{bid}@tabetai", f"DTSTAMP:{now}",
                  f"SEQUENCE:{b.get('sequence', 0)}",
                  f"DTSTART;TZID={b.get('tz','Asia/Tokyo')}:{b['start']}",
                  f"DTEND;TZID={b.get('tz','Asia/Tokyo')}:{b['end']}",
                  f"SUMMARY:{esc(b['title'])}",
                  f"LOCATION:{esc(b.get('location',''))}",
                  f"DESCRIPTION:{esc(b.get('description',''))}"]
        if b.get("url"):
            lines.append(f"URL:{b['url']}")
        lines += ["BEGIN:VALARM", "TRIGGER:-P1D", "ACTION:DISPLAY",
                  f"DESCRIPTION:{esc(t['alarm_1d'].format(title=b['title']))}", "END:VALARM",
                  "BEGIN:VALARM", "TRIGGER:-PT2H", "ACTION:DISPLAY",
                  f"DESCRIPTION:{esc(t['alarm_2h'].format(title=b['title']))}", "END:VALARM",
                  "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(fold(l) for l in lines) + "\r\n"

def main():
    ap = argparse.ArgumentParser(description="tabetai subscription-calendar feed")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="add or update a booking in the feed data")
    a.add_argument("--id", required=True); a.add_argument("--title", required=True)
    a.add_argument("--start", required=True, help="YYYYMMDDTHHMMSS local")
    a.add_argument("--end", required=True); a.add_argument("--tz", default="Asia/Tokyo")
    a.add_argument("--location", default=""); a.add_argument("--description", default="")
    a.add_argument("--url", default="")
    r = sub.add_parser("remove", help="remove a booking from the feed data")
    r.add_argument("--id", required=True)
    sub.add_parser("list", help="list bookings in the feed data")
    w = sub.add_parser("render", help="render the subscribable .ics feed")
    w.add_argument("--out", required=True)
    w.add_argument("--lang", default=DEFAULT_LANG, choices=sorted(I18N),
                   help="calendar UI language; set from the user's chat language")
    args = ap.parse_args()
    d = load()
    if args.cmd == "add":
        seq = d.get(args.id, {}).get("sequence", -1) + 1
        d[args.id] = {"title": args.title, "start": args.start, "end": args.end,
                      "tz": args.tz, "location": args.location,
                      "description": args.description, "url": args.url, "sequence": seq}
        save(d); print(f"added {args.id} (total {len(d)})")
    elif args.cmd == "remove":
        d.pop(args.id, None); save(d); print(f"removed {args.id} (total {len(d)})")
    elif args.cmd == "list":
        print(json.dumps(d, ensure_ascii=False, indent=2))
    elif args.cmd == "render":
        Path(args.out).write_text(render(d, args.lang)); print(f"wrote {args.out} ({len(d)} events)")

if __name__ == "__main__":
    main()
