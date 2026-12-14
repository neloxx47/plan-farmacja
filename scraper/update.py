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

sys.path.insert(0, os.path.dirname(__file__))
from parse_schedule import parse_pdf  # noqa: E402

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
    return found[-1]


GR_PREFIX = re.compile(r"^\s*gr\.?\s*[A-H]\s*\d\s*", re.I)
ABBR = {"ch": "chemia", "chem": "chemia", "og": "ogólna", "org": "organiczna", "j": "język",
        "analit": "analityczna"}
STOP = {"i", "z", "w", "we", "na", "o", "a", "do"}
NAME_END = re.compile(r"\s*-\s|\s*-$|\s+(?:sem|ćw|ćwiczenia|wykład|warsztat|gr|grupa|s|sala|aula)\b|\s+s\.|[;,]", re.I)


def course_name(text):
    text = GR_PREFIX.sub("", text)
    text = re.sub(r"\.(?=[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż])", ". ", text)  # "Ch.analityczna"
    name = NAME_END.split(text, maxsplit=1)[0].strip(" -")
    # adres na końcu nazwy ("Anatomia Kopernika 12", "WF Badurskiego 19")
    name = re.sub(r"\s+[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]+\s+\d+[a-z]?$", "", name)
    return name


def canon_words(name):
    out = []
    for w in name.lower().split():
        w2 = w.strip(".")
        out.append(ABBR.get(w2, w2))
    return [w for w in out if w]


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
        e["course"] = raw_key(e["text"])
    cnt = {}
    for e in events:
        cnt[e["course"]] = cnt.get(e["course"], 0) + 1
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
        # klucz jednowyrazowy będący początkiem dokładnie jednego dłuższego klucza
        if " " not in k:
            longer = [x for x in keys if x.startswith(k + " ") and x not in mapping]
            if len(longer) == 1:
                mapping[k] = longer[0]
    for e in events:
        e["course"] = mapping.get(e["course"], e["course"])


def build(year):
    link = find_link(year)
    print(f"  rok {year}: {link['url']} (wersja {link['version']})")
    pdf = get(link["url"])
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(pdf)
        path = f.name
    events = parse_pdf(path)
    os.unlink(path)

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
        c = courses.setdefault(e["course"], dict(key=e["course"], kinds={}, names={}, groups=set(), n=0))
        n = course_name(e["text"]) or "Zajęcia bez opisu w PDF"
        c["names"][n] = c["names"].get(n, 0) + 1
        c["kinds"][e["kind"]] = c["kinds"].get(e["kind"], 0) + 1
        c["groups"].update(e["groups"])
        c["n"] += 1
    course_list = []
    for c in courses.values():
        # najczęstsza pełna nazwa (pomijamy skróty z kropką, jeśli jest wersja pełna)
        names = sorted(c["names"].items(), key=lambda kv: (("." in kv[0]), len(kv[0]) > 45, -kv[1], -len(kv[0])))
        name = names[0][0]
        name = re.sub(r"^j\.\s*", "Język ", name, flags=re.I)
        kind = max(c["kinds"], key=c["kinds"].get)
        course_list.append(dict(key=c["key"], kind=kind, name=name[:1].upper() + name[1:],
                                groups=sorted(c["groups"]), count=c["n"],
                                default=(kind == "obowiazkowe")))
    course_list.sort(key=lambda c: (c["kind"] != "obowiazkowe", c["name"].lower()))

    return dict(
        year=year,
        source=link,
        pdf_sha1=hashlib.sha1(pdf).hexdigest(),
        events=out,
        courses=course_list,
    )


def main():
    years = [int(y) for y in (sys.argv[1:] or os.environ.get("YEARS", "1,2,3").split(","))]
    os.makedirs(OUT_DIR, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes")
    for y in years:
        target = os.path.join(OUT_DIR, f"rok{y}.json")
        old = None
        if os.path.exists(target):
            with open(target, encoding="utf-8") as f:
                old = json.load(f)
        data = build(y)
        changed = not old or old.get("pdf_sha1") != data["pdf_sha1"]
        data["checked_at"] = now
        data["changed_at"] = now if changed else old.get("changed_at", now)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        print(f"  zapisano {target} ({len(data['events'])} zajęć, {'ZMIANA' if changed else 'bez zmian'})")


if __name__ == "__main__":
    main()
