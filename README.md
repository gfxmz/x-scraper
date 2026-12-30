# x-scraper

A toolkit for building **documented, reproducible research corpora** from X (formerly Twitter) without access to the official API. It is designed for research on disinformation, political communication and coordinated campaigns on social media.

## Built on

x-scraper is **an extension of the existing tool [twscrape](https://github.com/vladkens/twscrape)** by [vladkens](https://github.com/vladkens), released under the MIT license. twscrape handles communication with X: requests to internal GraphQL endpoints, the account pool and rate limits. x-scraper adds a research layer on top:

- **YAML project configuration:** multiple jobs (accounts, hashtags, queries) run with a single command,
- **adaptive time windows:** a window returning too many results is split recursively, and windows with possible data loss are explicitly flagged,
- **multiple collection strategies at once:** search, timeline, timeline with replies, plus a **coverage report** with strategy-overlap estimates and a gap chart,
- **query variants:** spelling without diacritics, Cyrillic transliteration, snowball suggestions of related hashtags,
- **conversation context:** replies, quotes, retweeters and interaction networks,
- **account metadata history** and **post re-reads** (24 h / 7 d / 30 d), which capture reach dynamics, post deletions and account suspensions,
- **links and media:** short-link expansion, domains, a low-credibility source list, the Wayback Machine, perceptual image hashing and Community Notes,
- **coordinated inauthentic behaviour (CIB) indicators:** near-duplicate content, co-retweeting, synchronised activity and account creation dates,
- **text analysis:** normalisation, language detection, multilingual embeddings, BERTopic and network export to Gephi,
- **reproducibility:** query manifest, raw responses and dataset versioning with SHA-256 checksums,
- **ethics and data protection:** HMAC pseudonymisation, raw-data retention and dehydration (sharing IDs only).

All data is stored in **JSONL** files (append-only), and raw responses in JSONL.gz. The collected data needs no special software to open and loads easily in Python or R.

## Requirements

- Python ≥ 3.10
- At least one **secondary X account**. twscrape acts on behalf of logged-in users and the account may be suspended, so do not use your personal account.

## Installation

```bash
git clone https://github.com/gfxmz/x-scraper.git
cd x-scraper
python -m venv .venv
# Windows: .\.venv\Scripts\Activate.ps1   |   Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"                 # core + tests
pip install -e ".[media,analysis]"      # optional: images, CIB, topics
pytest -q
```

## Quick start

```bash
cp project.example.yaml project.yaml    # Windows: Copy-Item project.example.yaml project.yaml

# 1. secondary account: auth_token and ct0 cookies (x.com -> DevTools -> Application -> Cookies)
x-scraper add-account --username account1 --cookies "auth_token=XXX; ct0=YYY"
x-scraper health

# 2. collection (can be interrupted and resumed with the same command)
x-scraper run
x-scraper run --job president_official --no-context

# 3. quality control
x-scraper coverage          # coverage_report.md + coverage_timeline.png
x-scraper snowball          # related hashtag suggestions
```

`project.yaml` is used by default; point to another file with `-c`. You can also run `python -m xscraper` instead of `x-scraper`.

## All commands

| Command | Action |
|---|---|
| `add-account`, `health` | add an account from cookies, account pool status |
| `run [--job N] [--no-context]` | collect the jobs defined in YAML |
| `snapshot` | re-read posts: metrics, availability, author status |
| `links` | expand short links, domains, low-credibility list, Wayback |
| `media` | download images, perceptual hash, repetition clusters |
| `notes TSV [--status-tsv]` | join public Community Notes data |
| `analyze text\|cib\|topics\|all` | normalisation and language, CIB indicators, embeddings + BERTopic |
| `network [--pseudonymize]` | reply/quote/retweet/mention networks in GEXF and GraphML |
| `coverage`, `snowball` | coverage report, hashtag candidates |
| `export [--pseudonymize]` | CSV (UTF-8 with BOM) and indented JSON |
| `dehydrate` | `tweet_ids.txt` for sharing |
| `freeze [--label]` | freeze a dataset version with `SHA256SUMS` |
| `purge-raw [--days]` | delete raw responses after the retention period |
| `config` | show the effective configuration |

## Data layout (`data/<project>/`)

| File | Contents |
|---|---|
| `tweets.jsonl` | unique posts |
| `provenance.jsonl` | every hit of a post: job, strategy, query |
| `users.jsonl` | account observations over time (≤ 1 per account per day) |
| `edges.jsonl` | reply / quote / retweet / mention relations |
| `media.jsonl`, `links.jsonl` | media and links |
| `manifest.jsonl` | log of runs, windows, errors and software versions |
| `snapshots.jsonl` | post re-reads |
| `raw/*.jsonl.gz` | raw X responses |
| `state.json` | resume state |
| `frozen/` | frozen dataset versions |

## Continuous collection

Windows (Task Scheduler):

```powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path; $dir = (Get-Location).Path
schtasks /Create /SC HOURLY /MO 6 /TN "x-scraper-run" /TR "cmd /c cd /d $dir && `"$py`" -m xscraper run"
schtasks /Create /SC DAILY /ST 04:00 /TN "x-scraper-snapshot" /TR "cmd /c cd /d $dir && `"$py`" -m xscraper snapshot"
```

Linux (cron): `0 */6 * * * cd /path/to/x-scraper && .venv/bin/x-scraper run`

A `.lock` file prevents concurrent runs on the same project. Set `until: null` in a job for ongoing monitoring.

## Architecture

```
xscraper/
├── cli.py         commands
├── collector.py   adaptive windows, strategies, context, manifest
├── backends.py    Backend interface: twscrape (default) + fallback skeleton
├── queries.py     query variants, snowball
├── pacing.py      pacing, account health, webhook notifications
├── normalize.py   splitting records into posts, accounts, relations, media, links
├── store.py       JSONL store
├── enrich.py      snapshots, links, media, Community Notes
├── analysis.py    text, CIB, topics
└── reports.py     coverage, networks, export, pseudonymisation, freeze, retention
```

If twscrape stops working after changes on X, implement a new class inheriting from `Backend` and set `backend:` in the YAML. To detect response-format changes, copy a `raw/*.jsonl.gz` file to `tests/fixtures/`, and `pytest` will check whether the parser still reads posts.

## Methodology, limitations, ethics

[docs/METHODOLOGY.md](docs/METHODOLOGY.md) contains:
- a procedure description for a methods section,
- known limitations, such as the incompleteness of the X search index and the timeline cap,
- the operationalisation of the CIB indicators,
- GDPR and DSA Article 40 considerations,
- a data management plan template.

**Important:** the X Terms of Service restrict automated data collection. This tool is intended for non-commercial scientific research in the public interest. You are responsible for compliance with the law, the platform's terms and your ethics committee's requirements. Never commit collected data, `accounts.db` or cookies to the repository.

## Acknowledgements

- [twscrape](https://github.com/vladkens/twscrape) (MIT): the core X communication layer this tool builds on.
- [BERTopic](https://github.com/MaartenGr/BERTopic), [sentence-transformers](https://github.com/UKPLab/sentence-transformers), [datasketch](https://github.com/ekzhu/datasketch), [NetworkX](https://github.com/networkx/networkx), [Lingua](https://github.com/pemistahl/lingua-py), [ImageHash](https://github.com/JohannesBuchner/imagehash).

## License

MIT, see [LICENSE](LICENSE).
