"""Parser harmonogramu Farmacja UJ CM (PDF z siatką tygodniową).

Każda strona = jeden tydzień. Dla każdego dnia są kolumny grup A, B, C,
wiersze co 15 minut. Zajęcia to scalone komórki siatki (kolorowe albo białe
z kolorowym tekstem). Blok wykrywamy po brakujących liniach siatki.
"""
import re
import sys
import json
import datetime as dt
import pdfplumber

DAYS = ["Poniedziałek", "Wtorek", "Środa", "Czwartek", "Piątek", "Sobota", "Niedziela"]
DATE_RE = re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}$")
TOL = 1.3
DEBUG = False
SOFT = "\x00"  # miękkie przełamanie linii (bez spacji w PDF)


def _is_color(c):
    if c is None or isinstance(c, (int, float)):
        return False
    c = tuple(float(x) for x in c)
    if len(c) == 1:
        return False
    if len(c) == 3 and max(c) - min(c) < 0.02:
        return False
    return True


class UF:
    def __init__(self):
        self.p = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def parse_page(page):
    words = page.extract_words(keep_blank_chars=False)

    # --- kolumny grup (A, B, C, ... – liczba zależy od rocznika) ----------
    letters = [w for w in words if re.fullmatch(r"[A-H]", w["text"])]
    if not letters:
        return []
    header_top = min(w["top"] for w in letters)
    letters = sorted([w for w in letters if abs(w["top"] - header_top) < 3], key=lambda w: w["x0"])
    seq = [w["text"] for w in letters]
    per_day = seq.index("A", 1) if seq.count("A") > 1 else len(seq)
    if per_day < 1 or len(seq) % per_day:
        return []
    centers = [(w["x0"] + w["x1"]) / 2 for w in letters]
    colw = (centers[per_day - 1] - centers[0]) / (per_day - 1) if per_day > 1 else 29.4
    cols = [dict(day=i // per_day, letter=w["text"], cx=centers[i],
                 x0=centers[i] - colw / 2, x1=centers[i] + colw / 2)
            for i, w in enumerate(letters)]
    n_days = len(cols) // per_day
    header_bottom = max(w["bottom"] for w in letters)
    day_cx = [sum(c["cx"] for c in cols if c["day"] == d) / per_day for d in range(n_days)]

    # --- daty -------------------------------------------------------------
    day_dates = {}
    for d in (w for w in words if DATE_RE.match(w["text"]) and w["bottom"] <= header_top + 1):
        cx = (d["x0"] + d["x1"]) / 2
        di = min(range(n_days), key=lambda i: abs(day_cx[i] - cx))
        dd, mm, yy = d["text"].split(".")
        day_dates[di] = f"{int(dd):02d}.{int(mm):02d}.{yy}"
    if not day_dates:
        return []
    ref_di, ref = next(iter(day_dates.items()))
    ref_d = dt.datetime.strptime(ref, "%d.%m.%Y").date()
    for di in range(n_days):
        day_dates.setdefault(di, (ref_d + dt.timedelta(days=di - ref_di)).strftime("%d.%m.%Y"))

    # --- wiersze ------------------------------------------------------------
    first_x = cols[0]["x0"]
    labels = [w for w in words if w["x1"] < first_x and w["top"] > header_bottom]
    dash_tops = sorted({round(w["top"], 1) for w in labels if w["text"] == "-"})
    if len(dash_tops) < 4:
        return []
    n_rows = len(dash_tops)
    # godzina pierwszego wiersza, np. "8 : 00 - 15" albo "7 : 30 - 45".
    # Minuty bierzemy z drugiego wiersza (": 45 - 60" -> pierwszy wiersz = :30).
    def row_tokens(y):
        ws_ = sorted([w for w in labels if abs(w["top"] - y) < 2.5],
                     key=lambda w: w["x0"])
        return [w["text"] for w in ws_]

    toks = row_tokens(dash_tops[0])
    row0 = "".join(toks)
    row1 = "".join(row_tokens(dash_tops[1]))
    start_min = 8 * 60
    mh = re.match(r"(\d{1,2})", row0)
    m1 = re.search(r":(\d{2})-", row1)
    if mh and m1:
        start_min = int(mh.group(1)) * 60 + (int(m1.group(1)) - 15) % 60
    elif mh:
        m0 = re.search(r":(\d{2})-", row0)
        start_min = int(mh.group(1)) * 60 + (int(m0.group(1)) if m0 else 0)
    segs = list(page.rects) + [dict(x0=l["x0"], x1=l["x1"], top=l["top"], bottom=l["bottom"],
                                    width=l["x1"] - l["x0"], height=l["bottom"] - l["top"])
                               for l in page.lines]
    hsegs = [r for r in segs if r["height"] < 1.6 and r["width"] > 3]
    vsegs = [r for r in segs if r["width"] < 1.6 and r["height"] > 3]

    grid_lines = sorted({round(r["top"], 1) for r in hsegs
                         if r["x0"] <= cols[0]["cx"] <= r["x1"] and r["top"] > header_bottom - 2})
    y_start = max([y for y in grid_lines if y <= dash_tops[0]], default=dash_tops[0] - 1.7)
    row_h = (dash_tops[-1] - dash_tops[0]) / (n_rows - 1)
    if DEBUG:
        print("DBG", dict(start=start_min, y_start=y_start, d0=dash_tops[0], row_h=row_h, n_rows=n_rows,
                          first=toks, hb=header_bottom, gl=grid_lines[:4]), file=sys.stderr)

    def yb(k):  # granica nad wierszem k
        return y_start + k * row_h

    def has_h(ci, k):
        x, y = cols[ci]["cx"], yb(k)
        return any(abs(r["top"] - y) < TOL and r["x0"] <= x <= r["x1"] for r in hsegs)

    def has_v(ci, ri):  # granica między kolumną ci i ci+1
        x = (cols[ci]["x1"] + cols[ci + 1]["x0"]) / 2
        y = yb(ri) + row_h / 2
        return any(abs((r["x0"] + r["x1"]) / 2 - x) < 2.5 and r["top"] <= y <= r["bottom"] for r in vsegs)

    # --- kolor komórek ----------------------------------------------------------
    fills = [r for r in page.rects if r.get("fill") and r["width"] > 3 and r["height"] > 3]
    color = {}
    for ci, c in enumerate(cols):
        for ri in range(n_rows):
            cy = yb(ri) + row_h / 2
            col = None
            for r in fills:
                if r["x0"] <= c["cx"] <= r["x1"] and r["top"] <= cy <= r["bottom"]:
                    col = r.get("non_stroking_color")
            if _is_color(col):
                color[(ci, ri)] = tuple(round(float(x), 2) for x in col)

    # --- scalanie komórek ---------------------------------------------------------
    uf = UF()
    for ci in range(len(cols)):
        for ri in range(n_rows):
            uf.find((ci, ri))
            if ri + 1 < n_rows and not has_h(ci, ri + 1):
                uf.union((ci, ri), (ci, ri + 1))
            if ci + 1 < len(cols) and cols[ci + 1]["day"] == cols[ci]["day"] and not has_v(ci, ri):
                uf.union((ci, ri), (ci + 1, ri))
    regions = {}
    for ci in range(len(cols)):
        for ri in range(n_rows):
            regions.setdefault(uf.find((ci, ri)), []).append((ci, ri))

    def cell_of(x, y):
        for ci, c in enumerate(cols):
            if c["x0"] - 1 <= x <= c["x1"] + 1:
                ri = int((y - y_start) // row_h)
                if 0 <= ri < n_rows:
                    return (ci, ri)
        return None

    # tekst składamy z pojedynczych znaków: litery w wąskich komórkach bywają
    # rozstrzelone, więc słowa dzielimy tylko na prawdziwych spacjach
    region_chars = {}
    for ch in page.chars:
        if ch["top"] <= header_bottom:
            continue
        cell = cell_of((ch["x0"] + ch["x1"]) / 2, (ch["top"] + ch["bottom"]) / 2)
        if cell:
            region_chars.setdefault(uf.find(cell), []).append(ch)

    out = []
    for root, cells in regions.items():
        chs = region_chars.get(root, [])
        ws = [c for c in chs if c["text"].strip()]
        colored = [color[c] for c in cells if c in color]
        if not ws and (not colored or len(cells) == 1):
            continue
        # kolorowy blok: zakres tylko z pokolorowanych komórek (puste komórki
        # bez linii siatki potrafią „przykleić się” do bloku)
        span = [c for c in cells if c in color] if colored else cells
        cis = sorted({c[0] for c in span})
        ris = sorted({c[1] for c in span})
        hexcol = None
        if colored and len(colored[0]) == 3:
            hexcol = "#%02x%02x%02x" % tuple(int(v * 255) for v in colored[0])
        out.append(dict(
            date=day_dates[cols[cis[0]]["day"]],
            day=DAYS[cols[cis[0]]["day"]],
            columns=[cols[c]["letter"] for c in cis],
            start_min=start_min + ris[0] * 15,
            end_min=start_min + (ris[-1] + 1) * 15,
            text=_clean(_chars_to_text(chs)),
            color=hexcol,
        ))
    return out


def _chars_to_text(chs):
    lines = []
    for c in sorted(chs, key=lambda c: c["top"]):
        if lines and abs(c["top"] - lines[-1][0]) < max(c["size"] * 0.5, 1.5):
            lines[-1][1].append(c)
        else:
            lines.append([c["top"], [c]])
    parts = []  # (tekst linii, czy kończy się prawdziwą spacją)
    for _, cs in lines:
        cs.sort(key=lambda c: c["x0"])
        buf, prev = "", None
        for c in cs:
            if c["text"].isspace():
                buf += " "
            else:
                if prev is not None and c["x0"] - prev["x1"] > c["size"] * 0.9:
                    buf += " "
                buf += c["text"]
            prev = c
        parts.append((buf.strip(), buf.endswith(" ")))
    out = ""
    for i, (t, _) in enumerate(parts):
        if not t:
            continue
        if out:
            prev_space = parts[i - 1][1]
            # brak spacji na końcu linii = być może wyraz przełamany; decyzja później
            out += " " if prev_space else SOFT
        out += t
    return out


def _clean(text):
    text = re.sub(r"\(cid:\d+\)", " ", text)
    text = re.sub(r"^[\s.;,:-]+", "", text)
    text = re.sub(r"([a-ząćęłńóśźż]{2})([A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż])", r"\1 \2", text)  # "aulaSzpital"
    text = re.sub(r"([a-ząćęłńóśźż])- ([a-ząćęłńóśźż])", r"\1\2", text)
    text = re.sub(r"(\d)\.(\d\d)-?\s*(\d{1,2})\.(\d\d)", r"\1.\2-\3.\4", text)
    return re.sub(r"\s+", " ", text).strip()


def _fix_split_words(events):
    """Skleja wyrazy przełamane w wąskich komórkach ("Patofizjol ogia", "angielsk i").

    W miejscu miękkiego przełamania (koniec linii bez spacji) sklejamy, chyba że
    obie części są samodzielnymi słowami spotykanymi gdzie indziej."""
    word = re.compile(r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]+")
    standalone, joined = set(), set()
    for e in events:
        for tok in e["text"].replace(SOFT, " " + SOFT + " ").split():
            if tok != SOFT:
                standalone.add(tok.lower())
        joined.update(t.lower() for t in e["text"].replace(SOFT, "").split())

    def decide(m):
        a, b = m.group(1), m.group(2)
        al, bl = a.lower(), b.lower()
        if (al + bl) in standalone:
            return a + b
        for k in range(1, min(3, len(bl))):  # "człowiek|aćw" -> "człowieka ćw"
            if (al + bl[:k]) in standalone and bl[k:] in standalone:
                return a + b[:k] + " " + b[k:]
        if al in standalone and bl in standalone and len(bl) > 2:
            return a + " " + b
        if b[:1].isupper():
            return a + " " + b
        return a + b

    for e in events:
        t = e["text"]
        t = re.sub(r"([A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]+)" + SOFT + r"([A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]+)", decide, t)
        t = re.sub(r"([a-ząćęłńóśźż])-" + SOFT + r"([a-ząćęłńóśźż])", r"\1\2", t)
        t = t.replace(SOFT, " ")
        # stare przełamania ze spacją, gdy sklejona forma występuje w harmonogramie
        toks, out, i = t.split(), [], 0
        while i < len(toks):
            if (i + 1 < len(toks) and toks[i].isalpha() and toks[i + 1].isalpha()
                    and (toks[i] + toks[i + 1]).lower() in standalone):
                out.append(toks[i] + toks[i + 1])
                i += 2
            else:
                out.append(toks[i])
                i += 1
        t = re.sub(r"\s+", " ", " ".join(out)).strip()
        t = re.sub(r"\b([A-Za-ząćęłńóśźż]{4,}) (gia|ogia|ą|ii)\b", r"\1\2", t)  # "Psycholo gia"
        e["text"] = t


def detect_groups(text):
    sub = sorted({a + b for a, b in re.findall(r"\b[Gg]r\.?\s*([A-H])\s*([12])\b", text)})
    num = set()
    for m in re.finditer(r"\bgr(?:upa|upy)?\.?\s*(\d{1,2}(?:\s*(?:i|,|/|oraz)\s*\d{1,2})*)(?!\d)", text, re.I):
        num.update(re.findall(r"\d{1,2}", m.group(1)))
    num = sorted(num, key=int)
    return sub, num


def fmt(m):
    return f"{m // 60}:{m % 60:02d}"


def parse_pdf(path):
    events = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            events.extend(parse_page(page))
    _fix_split_words(events)
    for e in events:
        e["subgroups"], e["groups"] = detect_groups(e["text"])
        e["start"], e["end"] = fmt(e.pop("start_min")), fmt(e.pop("end_min"))
        e["iso"] = dt.datetime.strptime(e["date"], "%d.%m.%Y").date().isoformat()
    events.sort(key=lambda e: (e["iso"], e["start"].zfill(5), e["columns"]))
    return events


if __name__ == "__main__":
    json.dump(parse_pdf(sys.argv[1]), sys.stdout, ensure_ascii=False, indent=1)
