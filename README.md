# Mój plan – Farmacja UJ CM

Aplikacja pokazuje **Twój** plan zajęć (dziś / tydzień / najbliższe) dla
**1.–5. roku** na podstawie oficjalnych harmonogramów PDF z wydziału,
przefiltrowany według roku, grupy (A–F / A–D / A–C), podgrupy i przedmiotów.
Ma też zakładkę **Sesja** (harmonogram egzaminów i zaliczeń z odliczaniem dni),
można oznaczać kolokwia, dopisywać notatki i wpisywać własne terminy.

## Jak to działa

```
strona wydziału ──► GitHub Actions (2× dziennie) ──► docs/data/rok1…rok5.json + sesja.json ──► aplikacja (GitHub Pages)
```

1. `scraper/update.py` wchodzi na stronę wydziału (semestr zimowy i letni),
   dla każdego roku znajduje link „N rok” i bierze najnowszy plik. Nazwa pliku zmienia się
   przy każdej aktualizacji, więc link nie jest nigdzie zapisany na sztywno.
2. `scraper/parse_schedule.py` czyta siatkę z PDF-a: dni, kolumny A/B/C,
   wiersze co 15 minut. Bloki zajęć wykrywa po brakujących liniach siatki,
   więc łapie i kolorowe bloki, i białe (fakultety).
3. `scraper/sessions.py` czyta tabele harmonogramu sesji zimowej i letniej → `docs/data/sesja.json`.
   Dopóki wydział nie opublikuje sesji na bieżący rok, aplikacja pokazuje zeszłoroczną z ostrzeżeniem.
4. Wynik planów trafia do `docs/data/rokN.json` (sam też rozpoznaje liczbę grup,
   godzinę początku siatki, skróty nazw przedmiotów i literówki).
5. `docs/index.html` przy **każdym otwarciu** pobiera świeży JSON, pokazuje
   tylko Twoje zajęcia i informuje, jeśli plan zmienił się od ostatniej wizyty.

## Uruchomienie (jednorazowo, ok. 10 minut, za darmo)

1. Załóż konto na <https://github.com> (jeśli nie masz).
2. Kliknij **New repository** → nazwa np. `plan-farmacja` → **Public** → *Create*.
3. Na stronie repozytorium: **Add file → Upload files** → przeciągnij **całą
   zawartość** tego folderu (`docs` razem z `icons`, `scraper`, `.github`, `requirements.txt`,
   `README.md`) → *Commit changes*.
   > Folder `.github` bywa ukryty w systemie. Jeśli go nie widać, włącz
   > pokazywanie ukrytych plików (macOS: Cmd+Shift+. ; Windows: Widok → Ukryte elementy).
4. **Settings → Actions → General → Workflow permissions** → zaznacz
   *Read and write permissions* → *Save*.
5. **Settings → Pages** → *Source: Deploy from a branch* → Branch `main`,
   folder `/docs` → *Save*.
6. **Actions → Aktualizuj harmonogram → Run workflow** (pierwsze ręczne uruchomienie).
7. Po 1–2 minutach aplikacja będzie pod adresem
   `https://TWOJA-NAZWA.github.io/plan-farmacja/`.

## Plan w kalendarzu (Google / iPhone)

Automat generuje też pliki kalendarza w `docs/cal/`: osobny dla każdej grupy
(np. `rok3-B1.ics`), dla każdego fakultetu/grupy z numerem i dla sesji.
W aplikacji: **⚙︎ Grupy → 📅 Dodaj do kalendarza** – pokazuje linki dla Twoich ustawień.
Subskrybowany kalendarz sam się aktualizuje, gdy wydział zmieni harmonogram.

## Instalacja na telefonie

To aplikacja instalowana z przeglądarki (PWA): ma własną ikonę, otwiera się
na pełnym ekranie i **działa bez internetu** (pokazuje ostatnio pobrany plan).

- **Android (Chrome):** otwórz adres → pojawi się „Zainstaluj aplikację”
  (albo menu ⋮ → *Zainstaluj aplikację*).
- **iPhone (Safari):** otwórz adres → *Udostępnij* (kwadrat ze strzałką) →
  *Do ekranu początkowego*.
- **Komputer (Chrome / Edge):** ikona instalacji w pasku adresu.

Aktualizacje aplikacji i harmonogramu przychodzą same przy otwarciu z internetem.

Od tej chwili harmonogram sprawdza się sam **codziennie o 6:17 i 18:17**.
Chcesz sprawdzić od razu? *Actions → Aktualizuj harmonogram → Run workflow*.

## Inne lata

Obsługiwane są lata 1–5 (`YEARS` w `.github/workflows/update.yml` i w `docs/index.html`).
Parser był sprawdzany na PDF-ach semestru zimowego 2026/27. W 5. roku fakultety ścieżek
(FA, FP, FK, FKl) są rozpoznawane osobno; komórka z kilkoma fakultetami pokazuje się,
jeśli chodzisz na którykolwiek z nich.

## Notatki, kolokwia i egzaminy

Są zapisane w przeglądarce telefonu, osobno dla każdego roku. Nie synchronizują
się między urządzeniami. W ustawieniach jest „Kopia zapasowa”: skopiuj ją
i zachowaj, a po zmianie telefonu wklej.

## Gdy coś przestanie działać

- Zakładka **Actions** pokazuje czerwony krzyżyk, jeśli pobieranie się nie udało
  (np. wydział zmienił stronę). GitHub wysyła wtedy maila.
- W stopce aplikacji widać datę wersji harmonogramu i ostatniego sprawdzenia.
  Jeśli „ostatnie sprawdzenie” jest stare, zajrzyj do Actions.
- Zawsze możesz kliknąć „Oryginalny PDF” w stopce i porównać.
