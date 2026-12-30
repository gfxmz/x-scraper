# x-scraper

Narzędzie do budowy **udokumentowanych, odtwarzalnych korpusów badawczych** z serwisu X (dawniej Twitter) bez dostępu do oficjalnego API. Powstało z myślą o badaniach nad dezinformacją, komunikacją polityczną i skoordynowanymi kampaniami w mediach społecznościowych.

## Na czym się opiera

x-scraper jest **rozwinięciem istniejącego narzędzia [twscrape](https://github.com/vladkens/twscrape)** autorstwa [vladkens](https://github.com/vladkens), udostępnionego na licencji MIT. Za komunikację z X odpowiada twscrape, czyli zapytania do wewnętrznych punktów końcowych GraphQL, zarządzanie pulą kont i obsługę limitów. x-scraper dodaje warstwę badawczą:

- **konfigurację projektu w YAML:** wiele zadań (konta, hashtagi, zapytania), uruchamianych jednym poleceniem,
- **adaptacyjne okna czasowe:** okno, które zwróciło za dużo wyników, dzieli się rekurencyjnie, a okna z możliwą utratą danych są jawnie oznaczane,
- **kilka strategii zbierania naraz:** wyszukiwanie, oś czasu, oś czasu z odpowiedziami, oraz **raport pokrycia** z oceną nakładania się strategii i wykresem luk,
- **warianty zapytań:** pisownia bez diakrytyków, transliteracja cyrylicy, propozycje powiązanych hashtagów metodą kuli śnieżnej,
- **kontekst rozmów:** odpowiedzi, cytaty, konta podające dalej, sieci interakcji,
- **historię metadanych kont** oraz **ponowne odczyty wpisów** (24 h / 7 d / 30 d), które pokazują dynamikę zasięgu oraz usunięcia wpisów i zawieszenia kont,
- **pracę z linkami i mediami:** rozwijanie skrótów, domeny, lista źródeł o niskiej wiarygodności, Wayback Machine, perceptual hash obrazów, Community Notes,
- **wskaźniki skoordynowanych zachowań (CIB):** prawie identyczne treści, wspólne podawanie dalej, synchroniczna aktywność, daty założenia kont,
- **analizę tekstu:** normalizacja, detekcja języka, embeddingi wielojęzyczne, BERTopic, eksport sieci do Gephi,
- **odtwarzalność:** manifest zapytań, surowe odpowiedzi, wersjonowanie zbiorów z sumami SHA-256,
- **etykę i ochronę danych:** pseudonimizacja HMAC, retencja danych surowych, dehydratacja (udostępnianie wyłącznie ID).

Wszystkie dane są zapisywane w plikach **JSONL** (append-only), a surowe odpowiedzi w JSONL.gz. Zebrane dane da się otworzyć bez specjalnego oprogramowania i łatwo wczytać w Pythonie lub R.

## Wymagania

- Python ≥ 3.10
- Co najmniej jedno **pomocnicze konto X**. twscrape działa w imieniu zalogowanych użytkowników, a konto może zostać zablokowane, dlatego nie używaj konta prywatnego.

## Instalacja

```bash
git clone https://github.com/gfxmz/x-scraper.git
cd x-scraper
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1   |   Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"                 # rdzeń + testy
pip install -e ".[media,analysis]"      # opcjonalnie: obrazy, CIB, tematy
pytest -q
```

## Szybki start

```bash
cp project.example.yaml project.yaml    # Windows: Copy-Item project.example.yaml project.yaml

# 1. konto pomocnicze: ciasteczka auth_token i ct0 (x.com -> DevTools -> Application -> Cookies)
x-scraper add-account --username konto1 --cookies "auth_token=XXX; ct0=YYY"
x-scraper health

# 2. zbieranie (można przerwać i wznowić tym samym poleceniem)
x-scraper run
x-scraper run --job prezydent_kprp --no-context

# 3. kontrola jakości
x-scraper coverage          # coverage_report.md + coverage_timeline.png
x-scraper snowball          # propozycje powiązanych hashtagów
```

Domyślnie używany jest plik `project.yaml`, a inny wskażesz opcją `-c`. Zamiast `x-scraper` możesz też uruchamiać `python -m xscraper`.

## Wszystkie polecenia

| Polecenie | Działanie |
|---|---|
| `add-account`, `health` | dodanie konta z ciasteczek, stan puli kont |
| `run [--job N] [--no-context]` | zbieranie zadań z YAML |
| `snapshot` | ponowne odczyty wpisów: metryki, dostępność, status autora |
| `links` | rozwijanie skrótów, domeny, lista niskiej wiarygodności, Wayback |
| `media` | pobranie obrazów, perceptual hash, klastry powtórzeń |
| `notes TSV [--status-tsv]` | dołączenie publicznych danych Community Notes |
| `analyze text\|cib\|topics\|all` | normalizacja i język, wskaźniki CIB, embeddingi + BERTopic |
| `network [--pseudonymize]` | sieci reply/quote/retweet/mention w GEXF i GraphML |
| `coverage`, `snowball` | raport pokrycia, kandydaci hashtagów |
| `export [--pseudonymize]` | CSV (UTF-8 z BOM) i wcięty JSON |
| `dehydrate` | `tweet_ids.txt` do udostępnienia |
| `freeze [--label]` | zamrożenie wersji zbioru z `SHA256SUMS` |
| `purge-raw [--days]` | usunięcie surowych odpowiedzi po okresie retencji |
| `config` | efektywna konfiguracja |

## Struktura danych (`data/<projekt>/`)

| Plik | Zawartość |
|---|---|
| `tweets.jsonl` | unikalne wpisy |
| `provenance.jsonl` | każde trafienie wpisu: zadanie, strategia, zapytanie |
| `users.jsonl` | obserwacje kont w czasie (≤ 1 dziennie na konto) |
| `edges.jsonl` | relacje reply / quote / retweet / mention |
| `media.jsonl`, `links.jsonl` | media i linki |
| `manifest.jsonl` | dziennik uruchomień, okien, błędów i wersji oprogramowania |
| `snapshots.jsonl` | ponowne odczyty |
| `raw/*.jsonl.gz` | surowe odpowiedzi X |
| `state.json` | stan wznawiania |
| `frozen/` | zamrożone wersje zbioru |

## Praca ciągła

Windows (Harmonogram zadań):

```powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path; $dir = (Get-Location).Path
schtasks /Create /SC HOURLY /MO 6 /TN "x-scraper-run" /TR "cmd /c cd /d $dir && `"$py`" -m xscraper run"
schtasks /Create /SC DAILY /ST 04:00 /TN "x-scraper-snapshot" /TR "cmd /c cd /d $dir && `"$py`" -m xscraper snapshot"
```

Linux (cron): `0 */6 * * * cd /ścieżka/x-scraper && .venv/bin/x-scraper run`

Plik `.lock` blokuje równoległe uruchomienia na jednym projekcie. Ustaw `until: null` w zadaniu, aby monitorować na bieżąco.

## Architektura

```
xscraper/
├── cli.py         polecenia
├── collector.py   adaptacyjne okna, strategie, kontekst, manifest
├── backends.py    interfejs Backend: twscrape (domyślny) + szkielet zapasowy
├── queries.py     warianty zapytań, snowball
├── pacing.py      tempo pracy, zdrowie kont, powiadomienia webhook
├── normalize.py   podział rekordu na wpisy, konta, relacje, media, linki
├── store.py       magazyn JSONL
├── enrich.py      snapshoty, linki, media, Community Notes
├── analysis.py    tekst, CIB, tematy
└── reports.py     pokrycie, sieci, eksport, pseudonimizacja, freeze, retencja
```

Gdy twscrape przestanie działać po zmianach w X, zaimplementuj nową klasę dziedziczącą po `Backend` i ustaw `backend:` w YAML. Aby wykrywać zmiany formatu odpowiedzi, skopiuj plik `raw/*.jsonl.gz` do `tests/fixtures/`, a `pytest` sprawdzi, czy parser nadal odczytuje wpisy.

## Metodologia, ograniczenia, etyka

[docs/METODOLOGIA.md](docs/METODOLOGIA.md) zawiera:
- opis procedury do rozdziału metodologicznego,
- znane ograniczenia, np. niekompletność indeksu wyszukiwania X i limit osi czasu,
- operacjonalizację wskaźników CIB,
- kwestie RODO i art. 40 DSA,
- szablon planu zarządzania danymi.

**Ważne:** regulamin X ogranicza automatyczne pobieranie danych. Narzędzie jest przeznaczone do niekomercyjnych badań naukowych prowadzonych w interesie publicznym. Użytkownik odpowiada za zgodność z prawem, regulaminem serwisu i wymogami komisji etycznej. Nie umieszczaj w repozytorium zebranych danych, pliku `accounts.db` ani ciasteczek.

## Podziękowania

- [twscrape](https://github.com/vladkens/twscrape) (MIT): rdzeń komunikacji z X, na którym opiera się to narzędzie.
- [BERTopic](https://github.com/MaartenGr/BERTopic), [sentence-transformers](https://github.com/UKPLab/sentence-transformers), [datasketch](https://github.com/ekzhu/datasketch), [NetworkX](https://github.com/networkx/networkx), [Lingua](https://github.com/pemistahl/lingua-py), [ImageHash](https://github.com/JohannesBuchner/imagehash).

## Licencja

MIT, zob. [LICENSE](LICENSE).
