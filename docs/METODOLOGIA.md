# Metodologia, ograniczenia i etyka

Dokument ma dwa zastosowania: zawiera fragmenty do rozdziału metodologicznego oraz punkty, które trzeba przedstawić komisji etycznej. Miejsca w nawiasach kwadratowych uzupełnij danymi z własnego projektu.

## 1. Procedura zbierania

Dane zebrano narzędziem xscraper [wersja z `manifest.jsonl`, pole `xscraper`], z backendem twscrape [wersja z `manifest.jsonl`, pole `versions.twscrape`]. Backend korzysta z wewnętrznych punktów końcowych GraphQL serwisu X, wywoływanych w imieniu zalogowanych kont pomocniczych. Konfigurację projektu identyfikuje suma SHA-256 [`config_sha256`].

**Strategie.** Dla każdego konta wykorzystano równolegle:
- wyszukiwanie `from:<login>`, prowadzone w kolejnych oknach czasowych,
- oś czasu profilu,
- oś czasu z odpowiedziami.

Hashtagi wyszukiwano razem z wariantami: bez znaków diakrytycznych, w transliteracji z cyrylicy oraz z listą powiązanych tagów. Listę powiązanych tagów rozszerzano metodą kuli śnieżnej; kandydatów z `snowball_*.json` zatwierdzał badacz.

**Adaptacyjne okna.** X zwraca na jedno zapytanie ograniczoną liczbę wyników. Dlatego zakres dat dzielono na okna [24 h]. Okno, które zwróciło co najmniej [1000] wpisów, dzielono rekurencyjnie na połowy, aż do minimum [60 min]. Okna, które pozostały nasycone przy minimalnym rozmiarze, są oznaczone w manifeście (`status: saturated`) jako miejsca możliwej utraty danych.

**Kontekst.** Dla [50] wpisów o największym zaangażowaniu pobrano odpowiedzi i cytaty (operator `quoted_tweet_id:`). Opcjonalnie pobrano też listy kont podających wpis dalej. Wpisy cytowane i podane dalej zapisywano jako osobne rekordy (`via: …:embedded`).

**Ponowne odczyty.** Wybrane wpisy odczytywano ponownie po [24 h, 7 d, 30 d] od pobrania. Rejestrowano metryki zaangażowania, dostępność wpisu i status konta autora (aktywne, chronione, usunięte lub zawieszone). Usunięcie wpisu traktowane jest jako dana badawcza.

**Tempo i stabilność.** Między zapytaniami stosowano losowe przerwy [3–9 s] oraz dłuższe przerwy co [40] okien. Limity zapytań obsługiwało twscrape przez rotację kont. Każdy błąd jest zapisany w manifeście, a okno zakończone błędem nie jest zamykane i zostaje powtórzone.

## 2. Ocena kompletności

Plik `coverage_report.md` zawiera:
- liczbę wpisów z każdej strategii,
- liczbę wpisów, które znalazła tylko jedna strategia,
- podobieństwo Jaccarda między strategiami,
- liczbę okien pustych, podzielonych i nasyconych.

Wykres `coverage_timeline.png` pokazuje rozkład czasowy wpisów z zaznaczeniem pustych i nasyconych okien. Pozwala to odróżnić brak aktywności od luki technicznej.

**Znane ograniczenia, które należy raportować:**
1. **Indeks wyszukiwania X nie jest kompletny.** Zwłaszcza dla starszych okresów zwraca próbę o nieznanym doborze. Korpus nie jest więc populacją wpisów.
2. **Oś czasu profilu** obejmuje około 3200 ostatnich wpisów.
3. **Wpisy usunięte przed pobraniem** są niedostępne. Wpisy kont chronionych i zawieszonych są niewidoczne.
4. **Wyświetlenia (`viewCount`)** są metryką platformy o nieopublikowanej definicji.
5. **Wynik zależy od kont pomocniczych.** Ustawienia konta, w tym filtr treści wrażliwych i język, mogą wpływać na wyniki. Dla odtwarzalności używaj kont o domyślnych ustawieniach.
6. **Lista kont podających dalej** jest obcięta przez X i nie zawiera dat.

## 3. Wskaźniki skoordynowanych zachowań (CIB)

Wskaźniki są heurystykami przesiewowymi. Wskazują przypadki do analizy jakościowej i nie stanowią dowodu nieautentyczności.

| Wskaźnik | Operacjonalizacja | Parametry |
|---|---|---|
| Prawie identyczne treści | MinHash/LSH na 3-gramach słów znormalizowanego tekstu; klaster ≥ N różnych kont | próg 0.8, N=3 |
| Wspólne podawanie dalej | pary kont podające ten sam wpis w ciągu Δt sekund, ≥ k razy | Δt=60, k=3 |
| Synchroniczność | Jaccard zbiorów minutowych przedziałów aktywności | ≥0.5, ≥20 wpisów |
| Daty założenia kont | dni, w których założono ≥ M kont obecnych w korpusie | M=5 |

Alternatywne wyjaśnienia, które należy rozważyć: harmonogramy redakcyjne, oficjalne kampanie, automatyczne konta informacyjne, wspólny moment wydarzenia (efekt bodźca).

## 4. Analiza tekstu

Normalizacja zastępuje adresy URL, wzmianki i emoji znacznikami `<URL>`, `<USER>` i `<EMOJI>`. Język określa pole `lang` z X, a niezależnie także detektor Lingua. Embeddingi powstają modelem `intfloat/multilingual-e5-base` z prefiksem `passage:`. Tematy wyznacza BERTopic, a minimalny rozmiar tematu wynosi [15]. Ten sam model warto stosować w korpusach z Telegrama, aby wyniki były porównywalne. Nazwy tematów nadaje badacz na podstawie słów kluczowych i przykładowych wpisów.

## 5. Etyka i prawo

**Regulamin X.** Regulamin X zabrania automatycznego pobierania danych bez zgody serwisu. To ryzyko należy ujawnić komisji etycznej, razem z uzasadnieniem interesu publicznego i proporcjonalności, a także w sekcji ograniczeń publikacji. Konta pomocnicze mogą zostać zablokowane.

**Legalna alternatywa.** Art. 40 ust. 12 aktu o usługach cyfrowych ([Rozporządzenie (UE) 2022/2065](https://eur-lex.europa.eu/eli/reg/2022/2065/oj)) zobowiązuje bardzo duże platformy do udostępniania danych publicznie dostępnych badaczom spełniającym warunki. Dostęp do danych niepublicznych przyznaje art. 40 ust. 4 i 8, za pośrednictwem koordynatora ds. usług cyfrowych. Warto równolegle złożyć wniosek i opisać ten tryb w metodologii. Sprawdź aktualny stan wyznaczenia koordynatora w Polsce.

**RODO.** Dane osobowe, w tym nazwy użytkowników i treści wpisów, przetwarzane są w celach badawczych na podstawie art. 6 ust. 1 lit. e lub f oraz z zabezpieczeniami z art. 89 ([Rozporządzenie (UE) 2016/679](https://eur-lex.europa.eu/eli/reg/2016/679/oj)). Treści dotyczące poglądów politycznych są szczególną kategorią danych z art. 9, a podstawę ich przetwarzania stanowi art. 9 ust. 2 lit. e lub j. Zastosowane środki:
- **Pseudonimizacja:** HMAC-SHA256 z tajną solą przechowywaną osobno (`XC_SALT`). Wyjątek stanowi jawna lista kont publicznych (`privacy.public_accounts`): instytucji i osób pełniących funkcje publiczne, wypowiadających się w tej roli.
- **Minimalizacja danych:** do analizy trafiają eksporty pseudonimizowane, a surowe dane są usuwane po [365] dniach (`purge-raw`).
- **Udostępnianie:** publicznie udostępniany jest wyłącznie plik `tweet_ids.txt` (dehydratacja). Inni badacze odtwarzają z niego zbiór, a wpisy usunięte przez autorów nie są odtwarzane.
- **Cytowanie:** wpisy osób prywatnych w publikacjach parafrazować, ponieważ dosłowny cytat umożliwia identyfikację przez wyszukiwarkę.

## 6. Plan zarządzania danymi (szablon)

| Element | Opis |
|---|---|
| Rodzaj danych | Wpisy, metadane kont, relacje, media (hash), metryki w czasie; format JSONL/JSON/CSV/GEXF |
| Wolumen | [szacunek] |
| Przechowywanie | Zaszyfrowany dysk [BitLocker/VeraCrypt]; kopia zapasowa [miejsce]; dostęp: [osoby] |
| Klucz pseudonimizacji | Przechowywany oddzielnie od danych [menedżer haseł], zniszczony po [data] |
| Wersjonowanie | `freeze` z sumami SHA-256 dla każdej wersji analitycznej |
| Retencja | Surowe odpowiedzi: [365] dni; dane pseudonimizowane: [okres wymagany przez uczelnię] |
| Udostępnianie | Lista ID + kod + konfiguracja YAML w repozytorium [Zenodo/RepOD] |
| Zgoda etyczna | [numer decyzji komisji] |

## 7. Community Notes

Publiczne zrzuty notatek pobiera się ręcznie ze strony [Community Notes – Download data](https://x.com/i/communitynotes/download-data). Komenda `notes` łączy je z korpusem po `tweetId`. Status notatki (np. `CURRENTLY_RATED_HELPFUL`) pochodzi z pliku `noteStatusHistory`.
