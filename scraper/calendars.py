"""Pliki kalendarza (.ics) do subskrypcji w Google / Apple / Outlook.

docs/cal/rok{N}-{grupa}.ics          – zajęcia obowiązkowe grupy (np. rok3-B1.ics, rok1-C.ics)
docs/cal/rok{N}-x-{przedmiot}[-gr{K}].ics – fakultety i zajęcia z numerem grupy
docs/cal/rok{N}-sesja.ics            – egzaminy i zaliczenia z harmonogramu sesji (bieżący rok akad.)
docs/cal/index.json                  – spis plików dla aplikacji
"""
import datetime as dt
import hashlib
import json
import os
import re
import unicodedata

TZ = "Europe/Warsaw"
VTIMEZONE = """BEGIN:VTIMEZONE
TZID:Europe/Warsaw
BEGIN:DAYLIGHT
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
TZNAME:CEST
DTSTART:19700329T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
TZNAME:CET
DTSTART:19701025T030000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
END:VTIMEZONE"""
ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}


def slug(s):
    s = s.replace("ł", "l").replace("Ł", "L")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()
    return s[:48] or "x"


def esc(t):
    return (t or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line):
    b = line.encode("utf-8")
    if len(b) <= 75:
        return line
    out, cur = [], b""
    for ch in line:
        e = ch.encode("utf-8")
        if len(cur) + len(e) > (75 if not out else 74):
            out.append(cur.decode("utf-8"))
            cur = b""
        cur += e
    out.append(cur.decode("utf-8"))
    return "\r\n ".join(out)


def stamp(iso, hm):
    h, m = hm.split(":")
    return iso.replace("-", "") + f"T{int(h):02d}{int(m):02d}00"


def uid(*parts):
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:20] + "@plan-farmacja"


def write_ics(path, name, events, now):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//plan-farmacja//PL", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", f"X-WR-CALNAME:{esc(name)}", f"X-WR-TIMEZONE:{TZ}",
             "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H"]
    lines += VTIMEZONE.split("\n")
    dtstamp = now.strftime("%Y%m%dT%H%M%SZ")
    for e in events:
        lines += ["BEGIN:VEVENT", f"UID:{e['uid']}", f"DTSTAMP:{dtstamp}"]
        if e.get("start"):
            lines.append(f"DTSTART;TZID={TZ}:{stamp(e['iso'], e['start'])}")
            end = e.get("end") or e["start"]
            lines.append(f"DTEND;TZID={TZ}:{stamp(e['iso'], end)}")
        else:
            d = dt.date.fromisoformat(e["iso"])
            lines.append(f"DTSTART;VALUE=DATE:{d.strftime('%Y%m%d')}")
            lines.append(f"DTEND;VALUE=DATE:{(d + dt.timedelta(days=1)).strftime('%Y%m%d')}")
        lines.append(f"SUMMARY:{esc(e['summary'])}")
        if e.get("location"):
            lines.append(f"LOCATION:{esc(e['location'])}")
        if e.get("description"):
            lines.append(f"DESCRIPTION:{esc(e['description'])}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(fold(l) for l in lines) + "\r\n")


TYPE_RE = re.compile(r"(wykład\w*|ćwiczenia|ćw\.?|sem\.?\s*\+\s*ćw\.?|sem\.?|seminarium|warszt\w*|PBL)", re.I)


def ev_type(text):
    m = TYPE_RE.search(text)
    if not m:
        return ""
    k = m.group(1).lower()
    if k.startswith("wyk"):
        return "wykład"
    if "+" in k:
        return "sem.+ćw."
    if k.startswith("ćw"):
        return "ćwiczenia"
    if k.startswith("warszt"):
        return "warsztat"
    if k == "pbl":
        return "PBL"
    return "seminarium"


SEP = re.compile(r"\s*-\s|\s+(?=(?:sem|ćw|ćwiczenia|wykład|warszt\w*|PBL|sala|aula|s)\b)|\s+(?=s\.)|[;,]", re.I)


def location(text, name):
    """Wszystko po nazwie przedmiotu i rodzaju zajęć (sala, adres, "zdalnie")."""
    t = re.sub(r"^\s*gr\.?\s*[A-H]\s*\d\s*", "", text, flags=re.I)
    if t.lower().startswith(name.lower()):
        t = t[len(name):]
    else:
        m = SEP.search(t)
        t = t[m.start():] if m else ""
    t = t.strip(" -;,.:")
    t = re.sub(r"^(?:wykład\w*|ćwiczenia|ćw\.?|sem\.?\s*\+\s*ćw\.?|sem\.?|seminarium|warszt\w*|PBL)\b\.?", "", t, flags=re.I)
    return t.strip(" -;,.:")[:90]


def to_vevent(e, names, year, version, tag):
    name = names.get(e["course"], e["course"])
    t = ev_type(e["text"])
    return dict(uid=uid(str(year), tag, e["iso"], e["start"], e["text"]), iso=e["iso"],
                start=e["start"], end=e["end"],
                summary=f"{name}" + (f" ({t})" if t else ""),
                location=location(e["text"], name),
                description=f"{e['text']}\n\nHarmonogram Farmacja {ROMAN[year]} rok, wersja z {version}. "
                            f"Zmiany pobierane automatycznie.")


def build_calendars(out_dir, now, years):
    cal_dir = os.path.join(out_dir, "..", "cal")
    os.makedirs(cal_dir, exist_ok=True)
    keep, index = set(), {"generated_at": now.isoformat(timespec="minutes"), "years": {}}
    for year in years:
        p = os.path.join(out_dir, f"rok{year}.json")
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        version = data["source"].get("version") or "?"
        names = {c["key"]: c["name"] for c in data["courses"]}
        events = data["events"]
        default = {c["key"] for c in data["courses"] if c.get("default")}
        letters = sorted({c for e in events if e["kind"] != "fakultet" for c in e["columns"]})
        subs = sorted({s[1:] for e in events for s in e["subgroups"]})
        info = dict(groups=[], extras=[])
        # --- grupy (obowiązkowe) ---
        for col in letters:
            for sub in (subs or [""]):
                sel = []
                for e in events:
                    keys = e.get("courses") or [e["course"]]
                    if not any(k in default for k in keys) or e["kind"] == "fakultet" or e["groups"]:
                        continue
                    if col not in e["columns"]:
                        continue
                    if e["subgroups"] and (col + sub) not in e["subgroups"]:
                        continue
                    sel.append(to_vevent(e, names, year, version, "g"))
                gid = col + sub
                fn = f"rok{year}-{gid}.ics"
                write_ics(os.path.join(cal_dir, fn), f"Farmacja {ROMAN[year]} rok – gr. {gid}", sel, now)
                keep.add(fn)
                info["groups"].append(dict(col=col, sub=sub, file=fn, count=len(sel)))
        # --- fakultety i zajęcia z numerem grupy ---
        for c in data["courses"]:
            key, fak = c["key"], c["kind"] == "fakultet" or not c.get("default")
            variants = c["groups"] or [None]
            for g in variants:
                sel = []
                for e in events:
                    keys = e.get("courses") or [e["course"]]
                    if key not in keys:
                        continue
                    if fak:
                        if e["groups"] and g is not None and g not in e["groups"]:
                            continue
                    else:
                        # przedmiot obowiązkowy: tu tylko zajęcia "gr N" (reszta jest w kalendarzu grupy)
                        if not e["groups"] or (g is not None and g not in e["groups"]):
                            continue
                    sel.append(to_vevent(e, names, year, version, "x"))
                if not sel:
                    continue
                fn = f"rok{year}-x-{slug(key)}" + (f"-gr{g}" if g else "") + ".ics"
                label = c["name"] + (f" – gr {g}" if g else "")
                write_ics(os.path.join(cal_dir, fn), f"{ROMAN[year]} rok: {label}", sel, now)
                keep.add(fn)
                info["extras"].append(dict(course=key, group=g, label=label, file=fn, count=len(sel),
                                           fakultet=fak))
        index["years"][str(year)] = info

    # --- sesja (tylko harmonogram na bieżący rok akademicki) ---
    sp = os.path.join(out_dir, "sesja.json")
    today = now.date()
    ay = f"{today.year}/{today.year + 1}" if today.month >= 10 else f"{today.year - 1}/{today.year}"
    sess = {}
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            for s in json.load(f).get("sessions", []):
                if s.get("academic_year") != ay:
                    continue
                for it in s["items"]:
                    for which, t in (("I termin", it.get("t1")), ("II termin", it.get("t2"))):
                        if not t or not t.get("iso"):
                            continue
                        kind = "Egzamin" if "egzamin" in it["form"].lower() else "Zaliczenie"
                        sess.setdefault(it["year"], []).append(dict(
                            uid=uid("sesja", s["name"], str(it["year"]), it["subject"], which),
                            iso=t["iso"], start=t.get("start") or "", end=t.get("end") or "",
                            summary=f"{kind}: {it['subject']} ({which})",
                            location=(t.get("room") or "").replace("\n", " · "),
                            description=f"{which}: {t['date']} {t['time']}\n{it.get('note', '')}\n"
                                        f"Koordynator: {it.get('email', '')}\nŹródło: {s.get('title', '')}"))
    for year in years:
        fn = f"rok{year}-sesja.ics"
        write_ics(os.path.join(cal_dir, fn), f"Farmacja {ROMAN[year]} rok – sesja",
                  sess.get(year, []), now)
        keep.add(fn)
        index["years"].setdefault(str(year), {})["session"] = dict(file=fn, count=len(sess.get(year, [])),
                                                                   academic_year=ay)
    # sprzątanie starych plików
    for fn in os.listdir(cal_dir):
        if fn.endswith(".ics") and fn not in keep:
            os.remove(os.path.join(cal_dir, fn))
    with open(os.path.join(cal_dir, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, separators=(",", ":"))
    return index
