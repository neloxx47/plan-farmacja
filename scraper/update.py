"""Pobiera najnowszy harmonogram Farmacji UJ CM i zapisuje go jako JSON.

Uruchamiany automatycznie przez GitHub Actions (patrz .github/workflows/update.yml).
Użycie lokalne:  python scraper/update.py 3
"""
import hashlib
import html
import json
import os
import re
import sys
import tempfile
import datetime as dt
import urllib.request
import pdfplumber

sys.path.insert(0, os.path.dirname(__file__))
from parse_schedule import parse_pdf  # noqa: E402
from sessions import find_session_links, parse_session_pdf  # noqa: E402
from calendars import build_calendars  # noqa: E402

BASE = "https://farmacja.cm.uj.edu.pl/pl/studenci/harmonogram-zajec-2/farmacja/"
PAGES = [BASE + "semestr-zimowy/", BASE + "semestr-letni/"]
OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "docs", "data")
UA = {"User-Agent": "Mozilla/5.0 (harmonogram-farmacja; prywatny student)"}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def find_link(year):
    """Szuka linku '<year> rok' na stronach semestrów; zwraca najnowszy."""
    found = []
    for page in PAGES:
        try:
            h = get(page).decode("utf-8", "replace")
        except Exception as e:  # strona semestru może chwilowo nie istnieć
            print(f"  ! nie udało się pobrać {page}: {e}")
            continue
        for m in re.finditer(r'<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>(?=(.{0,200}))', h, re.S | re.I):
            label = re.sub(r"<[^>]+>|\s+", " ", html.unescape(m.group(2))).strip()
            if not re.match(rf"^{year}\s*rok\b", label, re.I):
                continue
            after = re.sub(r"<[^>]+>|\s+", "", html.unescape(m.group(3)))
            dm = re.match(r"(\d{1,2}\.\d{1,2}\.\d{4})", after)
            up = re.search(r"/uploads/(\d{4})/(\d{2})/", m.group(1))
            found.append(dict(
                url=m.group(1),
                page=page,
                semester="zimowy" if "zimowy" in page else "letni",
                version=dm.group(1) if dm else None,
                uploaded=f"{up.group(1)}-{up.group(2)}" if up else "0000-00",
            ))
    if not found:
        raise SystemExit(f"Nie znaleziono linku do harmonogramu dla {year} roku")
    found.sort(key=lambda f: f["uploaded"])
    return found


def current_ay(today=None):
    d = today or dt.date.today()
    return f"{d.year}/{d.year + 1}" if d.month >= 10 else f"{d.year - 1}/{d.year}"


def pdf_meta(path):
    """Semestr i rok akademicki z nagłówka PDF ("semestr zimowy 2026/2027")."""
    with pdfplumber.open(path) as pdf:
        txt = (pdf.pages[0].extract_text() or "")[:600]
    m = re.search(r"semestr\w*\s+(zimow|letni)\w*\s+(\d{4})\s*/\s*(\d{4})", txt, re.I)
    if not m:
        return None, None
    return ("zimowy" if m.group(1).lower().startswith("zim") else "letni"), f"{m.group(2)}/{m.group(3)}"


GR_PREFIX = re.compile(r"^\s*gr\.?\s*[A-H]\s*\d\s*", re.I)
EXPAND = {"TPL": "Technologia postaci leku", "TPL II": "Technologia postaci leku II",
          "OF": "Opieka farmaceutyczna (OF)"}
ABBR = {"ch": "chemia", "chem": "chemia", "og": "ogólna", "org": "organiczna", "j": "język",
        "analit": "analityczna"}
STOP = {"i", "z", "w", "we", "na", "o", "a", "do"}
NAME_END = re.compile(r"\s*-\s|\s*-$|\s+(?:sem|ćw|ćwiczenia|wykład|warszt\w*|PBL|gr|grupa|s|sala|aula)\b|\s+s\.|[;,]", re.I)


def course_name(text):
    text = GR_PREFIX.sub("", text)
    text = re.sub(r"\.(?=[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])", ". ", text)  # "Ch.analityczna"
    name = NAME_END.split(text, maxsplit=1)[0].strip(" -:")
    # adres na końcu nazwy ("Anatomia Kopernika 12", "WF Badurskiego 19")
    name = re.sub(r"\s+[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]+\s+\d+[a-z]?$", "", name)
    return name


def canon_words(name):
    out = []
    for w in name.lower().split():
        w2 = w.strip(".")
        out.append(ABBR.get(w2, w2))
    return [w for w in out if w]


TRACK = re.compile(r"^\s*(FKl|(?:FK|FA|FP)(?![a-ząćęłńóśźż]))\s*[-:]?\s*(?=\S)")


def track_segments(text):
    """Fakultety 5. roku: "FA - X; FP - Y" -> [("FA", "X..."), ("FP", "Y...")]."""
    segs = []
    for part in re.split(r";\s*(?=(?:FKl|FK|FA|FP)\b)", text):
        m = TRACK.match(part)
        if m:
            rest = part[m.end():]
            rest = re.sub(r"^(?:wykład\s+e-?learning|wykład|sem)\s*-?\s*", "", rest, flags=re.I)
            rest = re.sub(r"^[\d.:]+\s*-?\s*[\d.:]*\s*", "", rest)   # "16:15-17.45 Wybrane..."
            segs.append((m.group(1), rest))
    return segs


def track_name(prefix, rest):
    name = re.split(r"\s+-\s|\s+(?:sem|ćw|wykład|warszt\w*|gr|s\.|sala|Wykład)\b|[;(]|\s\d", rest, maxsplit=1)[0]
    name = name.strip(" -:")
    return f"{prefix}: {name[:1].upper() + name[1:]}" if name else prefix


def raw_keys(text):
    segs = track_segments(text)
    if segs:
        out = []
        for pre, rest in segs:
            ws = canon_words(track_name(pre, rest).split(":", 1)[-1])
            ws = [w for w in ws if w not in STOP]
            out.append(pre.lower() + " " + " ".join(ws[:2]) if ws else pre.lower())
        return out
    return [raw_key(text)]


def raw_key(text):
    ws = canon_words(course_name(text))
    if not ws:
        return "?"
    if len(ws) > 1 and ws[1] not in STOP:
        return ws[0] + " " + ws[1]
    return ws[0]


def _lev1(a, b):
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    return any(a == b[:i] + b[i + 1:] for i in range(len(b)))


def assign_course_keys(events):
    """Ujednolica klucze przedmiotów: skróty, literówki, warianty nazw."""
    for e in events:
        e["courses"] = raw_keys(e["text"])
        e["course"] = e["courses"][0]
    cnt = {}
    for e in events:
        for k in e["courses"]:
            cnt[k] = cnt.get(k, 0) + 1
    keys = sorted(cnt, key=lambda k: -cnt[k])
    mapping = {}
    for k in keys:
        if k == "?":
            continue
        # literówka względem częstszego klucza
        for big in keys:
            if big == k or cnt[big] < cnt[k] or big in mapping:
                continue
            if len(k) >= 6 and _lev1(k, big):
                mapping[k] = big
                break
        if k in mapping:
            continue
        # skrócone wyrazy: "leki poch" -> "leki pochodzenia", "fk bad klin" -> "fk badania kliniczne"
        ws = k.split()
        def abbrev_of(x):
            xs = x.split()
            return (len(xs) == len(ws) and x != k and all(b.startswith(a) for a, b in zip(ws, xs))
                    and any(len(a) >= 3 and a != b for a, b in zip(ws, xs)))
        cand = [x for x in keys if abbrev_of(x) and cnt[x] >= 1]
        if len(cand) == 1:
            mapping[k] = cand[0]
            continue
        # ten sam fakultet raz z prefiksem ścieżki, raz bez: "leki generyczne" -> "fp leki generyczne"
        tracked = [x for x in keys if x.split()[0] in ("fa", "fp", "fk", "fkl") and x.split(None, 1)[-1] == k]
        if len(tracked) == 1:
            mapping[k] = tracked[0]
            continue
        # klucz jednowyrazowy będący początkiem dokładnie jednego dłuższego klucza
        if " " not in k:
            longer = [x for x in keys if x.startswith(k + " ") and x not in mapping]
            if len(longer) == 1:
                mapping[k] = longer[0]
    for e in events:
        e["courses"] = list(dict.fromkeys(mapping.get(k, k) for k in e["courses"]))
        e["course"] = e["courses"][0]


def build(year):
    """Łączy semestr zimowy i letni bieżącego roku akademickiego (jeśli oba są już na stronie)."""
    links = find_link(year)
    ay = current_ay()
    parts = []
    for link in links:
        pdf = get(link["url"])
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(pdf)
            path = f.name
        try:
            sem, pay = pdf_meta(path)
            link = dict(link, semester=sem or link["semester"], academic_year=pay)
            parts.append((link, pdf, path))
        except Exception:
            os.unlink(path)
    current = [p for p in parts if p[0]["academic_year"] == ay]
    use = current or parts[-1:]          # brak planu na bieżący rok -> najnowszy dostępny
    events = []
    for link, pdf, path in use:
        print(f"  rok {year}: {link['url']} ({link['semester']} {link['academic_year']}, wersja {link['version']})")
        events += parse_pdf(path)
    for _, _, path in parts:
        os.unlink(path)
    events.sort(key=lambda e: (e["iso"], e["start"].zfill(5)))
    link = max((u[0] for u in use), key=lambda l: l["uploaded"])
    pdf = b"".join(u[1] for u in use)
    sources = [u[0] for u in use]

    # śmieci z PDF (np. sam numer, który wylał się z sąsiedniej komórki)
    events = [e for e in events if re.search(r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]{2}", e["text"]) or not e["text"]]
    assign_course_keys(events)
    # zajęcia obowiązkowe = kolorowe bloki; fakultety = białe bloki (heurystyka –
    # w aplikacji i tak można włączyć/wyłączyć każdy przedmiot)
    seen, out = set(), []
    for e in events:
        e["kind"] = "obowiazkowe" if e["color"] else "fakultet"
        if e["kind"] == "fakultet":
            k = (e["iso"], e["start"], e["end"], e["text"])
            if k in seen:  # ten sam fakultet powtórzony w kolumnach A, B, C
                continue
            seen.add(k)
            e["columns"] = ["A", "B", "C"]
        out.append(e)

    courses = {}
    for e in out:
        segs = track_segments(e["text"])
        for i, key in enumerate(e["courses"]):
            c = courses.setdefault(key, dict(key=key, kinds={}, names={}, groups=set(), n=0))
            if segs and i < len(segs):
                n = track_name(*segs[i])
            else:
                n = course_name(e["text"]) or "Zajęcia bez opisu w PDF"
            c["names"][n] = c["names"].get(n, 0) + 1
            c["kinds"][e["kind"]] = c["kinds"].get(e["kind"], 0) + 1
            c["groups"].update(e["groups"])
            c["n"] += 1
    course_list = []
    for c in courses.values():
        # najczęstsza pełna nazwa (pomijamy skróty z kropką, jeśli jest wersja pełna)
        names = sorted(c["names"].items(), key=lambda kv: (("." in kv[0].split(":")[-1]), len(kv[0]) > 60, -kv[1], -len(kv[0])))
        name = names[0][0]
        name = re.sub(r"^j\.\s*", "Język ", name, flags=re.I)
        name = EXPAND.get(name, name)
        kind = max(c["kinds"], key=c["kinds"].get)
        course_list.append(dict(key=c["key"], kind=kind, name=name[:1].upper() + name[1:],
                                groups=sorted(c["groups"]), count=c["n"],
                                default=(kind == "obowiazkowe")))
    course_list.sort(key=lambda c: (c["kind"] != "obowiazkowe", c["name"].lower()))

    return dict(
        year=year,
        source=link,
        sources=sources,
        pdf_sha1=hashlib.sha1(pdf).hexdigest(),
        events=out,
        courses=course_list,
    )


def main():
    years = [int(y) for y in (sys.argv[1:] or os.environ.get("YEARS", "1,2,3,4,5").split(","))]
    os.makedirs(OUT_DIR, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")
    for y in years:
        target = os.path.join(OUT_DIR, f"rok{y}.json")
        old = None
        if os.path.exists(target):
            try:
                with open(target, encoding="utf-8") as f:
                    old = json.load(f)
            except ValueError:  # uszkodzony plik – po prostu zbuduj od nowa
                old = None
        data = build(y)
        changed = not old or old.get("pdf_sha1") != data["pdf_sha1"]
        data["checked_at"] = now
        data["changed_at"] = now if changed else old.get("changed_at", now)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        print(f"  zapisano {target} ({len(data['events'])} zajęć, {'ZMIANA' if changed else 'bez zmian'})")
    try:
        build_sessions(now)
    except Exception as e:  # sesja nie może zablokować aktualizacji planu
        print(f"  ! harmonogram sesji: {e}")
    try:
        idx = build_calendars(OUT_DIR, dt.datetime.now(dt.timezone.utc), years)
        n = sum(len(v.get("groups", [])) + len(v.get("extras", [])) + 1 for v in idx["years"].values())
        print(f"  kalendarze: {n} plików .ics")
    except Exception as e:
        print(f"  ! kalendarze: {e}")


def build_sessions(now):
    target = os.path.join(OUT_DIR, "sesja.json")
    old = None
    if os.path.exists(target):
        try:
            with open(target, encoding="utf-8") as f:
                old = json.load(f)
        except ValueError:
            old = None
    sessions = []
    for link in find_session_links(get):
        pdf = get(link["url"])
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(pdf)
            path = f.name
        try:
            data = parse_session_pdf(path)
        finally:
            os.unlink(path)
        data.update(name=link["name"], url=link["url"], page=link["page"], label=link["label"],
                    pdf_sha1=hashlib.sha1(pdf).hexdigest())
        print(f"  sesja {link['name']}: {data['academic_year']} – {len(data['items'])} pozycji")
        sessions.append(data)
    sig = sorted(x["pdf_sha1"] for x in sessions)
    changed = not old or sorted(x.get("pdf_sha1") for x in old.get("sessions", [])) != sig
    out = dict(sessions=sessions, checked_at=now,
               changed_at=now if changed else old.get("changed_at", now))
    with open(target, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
