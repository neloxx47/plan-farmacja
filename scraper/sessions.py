"""Harmonogram sesji (zimowej i letniej) dla kierunku Farmacja – tabela PDF.

Kolumny: Rok | Przedmiot | Forma weryfikacji | Email koordynatora |
         Termin poza sesją / ostatnie zajęcia | I termin (data, godzina, sala) |
         II termin (data, godzina, sala)
"""
import html
import re
import datetime as dt
import pdfplumber

BASE = "https://farmacja.cm.uj.edu.pl/pl/studenci/harmonogram-zajec-2/farmacja/"
PAGES = {"zimowa": BASE + "sesja-zimowa/", "letnia": BASE + "sesja-letnia/"}
DATE = re.compile(r"(\d{1,2})[.,](\d{1,2})[.,](\d{4})")


def find_session_links(get):
    out = []
    for name, page in PAGES.items():
        try:
            h = get(page).decode("utf-8", "replace")
        except Exception as e:
            print(f"  ! sesja {name}: {e}")
            continue
        for m in re.finditer(r'<a[^>]+href="([^"]+\.pdf)"[^>]*>(.*?)</a>', h, re.S | re.I):
            label = re.sub(r"<[^>]+>|\s+", " ", html.unescape(m.group(2))).strip()
            if "sesj" in (label + m.group(1)).lower():
                up = re.search(r"/uploads/(\d{4})/(\d{2})/", m.group(1))
                out.append(dict(name=name, page=page, url=m.group(1), label=label,
                                uploaded=f"{up.group(1)}-{up.group(2)}" if up else "0000-00"))
    # najnowszy plik dla każdej sesji
    best = {}
    for o in out:
        if o["name"] not in best or o["uploaded"] > best[o["name"]]["uploaded"]:
            best[o["name"]] = o
    return list(best.values())


def _clean(cell):
    if cell is None:
        return ""
    t = re.sub(r"_{2,}", "\n", str(cell))
    lines = [re.sub(r"\s+", " ", l).strip() for l in t.split("\n")]
    return "\n".join(l for l in lines if l)


def _dates(text):
    """Daty w kolejności występowania; z "20-21.01.2026" / "21 i 23.01.2026" bierze każdy dzień."""
    out = []
    for m in re.finditer(r"((?:\d{1,2}\s*(?:-|i|,)\s*)*\d{1,2})[.,](\d{1,2})[.,](\d{4})", text or ""):
        for d in re.findall(r"\d{1,2}", m.group(1)):
            try:
                out.append(dt.date(int(m.group(3)), int(m.group(2)), int(d)).isoformat())
            except ValueError:
                pass
    return out


def _term(date, time, room):
    date, time, room = _clean(date), _clean(time), _clean(room)
    if not (date or time or room):
        return None
    t = re.search(r"(\d{1,2})[.:](\d{2})\s*-\s*(\d{1,2})[.:](\d{2})", time)
    t1 = re.search(r"(\d{1,2})[.:](\d{2})", time)
    return dict(date=date, time=time, room=room, iso=(_dates(date) or [None])[0],
                start=f"{int(t1.group(1))}:{t1.group(2)}" if t1 else "",
                end=f"{int(t.group(3))}:{t.group(4)}" if t else "")


def parse_session_pdf(path):
    rows, title = [], ""
    with pdfplumber.open(path) as pdf:
        title = (pdf.pages[0].extract_text() or "").split("\n")[0].strip()
        for page in pdf.pages:
            for table in page.extract_tables():
                for r in table:
                    r = [(c if c is not None else "") for c in r]
                    if len(r) < 11:
                        r = r + [""] * (11 - len(r))
                    first = _clean(r[0])
                    if first.lower() == "rok" or _clean(r[5]).lower() == "data":
                        continue
                    if not first and not _clean(r[1]) and rows:
                        # dokończenie poprzedniego wiersza (komórki rozbite między wiersze)
                        prev = rows[-1]["_raw"]
                        for i in range(11):
                            if _clean(r[i]):
                                prev[i] = (prev[i] + "\n" + str(r[i])).strip()
                        continue
                    rows.append({"_raw": list(r)})
    out = []
    for row in rows:
        r = row["_raw"]
        year = re.search(r"\d", _clean(r[0]))
        if not year or not _clean(r[1]):
            continue
        item = dict(
            year=int(year.group(0)),
            subject=_clean(r[1]).replace("\n", " "),
            form=_clean(r[2]).replace("\n", " "),
            email=_clean(r[3]).replace("\n", ""),
            note=_clean(r[4]).replace("\n", " "),
            t1=_term(r[5], r[6], r[7]),
            t2=_term(r[8], r[9], r[10]),
        )
        out.append(item)
    ay = re.search(r"(\d{4})\s*/\s*(\d{4})", title)
    return dict(title=title, academic_year=f"{ay.group(1)}/{ay.group(2)}" if ay else "", items=out)


if __name__ == "__main__":
    import json, sys
    print(json.dumps(parse_session_pdf(sys.argv[1]), ensure_ascii=False, indent=1))
