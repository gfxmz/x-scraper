# Methodology, limitations and ethics

This document serves two purposes: it provides text for a methods section, and it lists the points to present to an ethics committee. Fill in the values in square brackets with data from your own project.

## 1. Collection procedure

Data was collected with x-scraper [version from `manifest.jsonl`, field `xscraper`], using the twscrape backend [version from `manifest.jsonl`, field `versions.twscrape`]. The backend uses X's internal GraphQL endpoints, called on behalf of logged-in secondary accounts. The project configuration is identified by its SHA-256 checksum [`config_sha256`].

**Strategies.** For each account, the following were used in parallel:
- `from:<login>` search, run over consecutive time windows,
- the profile timeline,
- the timeline including replies.

Hashtags were searched together with their variants: without diacritics, transliterated from Cyrillic, and with a list of related tags. The related-tag list was extended by snowball sampling; candidates from `snowball_*.json` were approved by the researcher.

**Adaptive windows.** X returns a limited number of results per query. The date range was therefore divided into windows of [24 h]. A window returning at least [1000] posts was split recursively in half, down to a minimum of [60 min]. Windows that remained saturated at the minimum size are flagged in the manifest (`status: saturated`) as places of possible data loss.

**Context.** For the [50] posts with the highest engagement, replies and quotes (the `quoted_tweet_id:` operator) were collected. Lists of retweeting accounts can optionally be collected as well. Quoted and retweeted posts were stored as separate records (`via: …:embedded`).

**Re-reads.** Selected posts were re-read [24 h, 7 d, 30 d] after collection. Engagement metrics, post availability and the author's account status (active, protected, deleted or suspended) were recorded. A post's deletion is treated as research data.

**Pacing and stability.** Random pauses of [3–9 s] were applied between queries, with longer breaks every [40] windows. Rate limits were handled by twscrape through account rotation. Every error is logged in the manifest, and a window that ended with an error is not closed and is retried.

## 2. Completeness assessment

The `coverage_report.md` file contains:
- the number of posts from each strategy,
- the number of posts found by only one strategy,
- the Jaccard similarity between strategies,
- the number of empty, split and saturated windows.

The `coverage_timeline.png` chart shows the temporal distribution of posts, with empty and saturated windows marked. This makes it possible to distinguish a lack of activity from a technical gap.

**Known limitations to report:**
1. **The X search index is incomplete.** Especially for older periods, it returns a sample of unknown selection. The corpus is therefore not a population of posts.
2. **The profile timeline** covers about 3,200 most recent posts.
3. **Posts deleted before collection** are unavailable. Posts from protected and suspended accounts are not visible.
4. **Views (`viewCount`)** are a platform metric with an unpublished definition.
5. **Results depend on the secondary accounts.** Account settings, including the sensitive-content filter and language, may affect results. For reproducibility, use accounts with default settings.
6. **Retweeter lists** are truncated by X and contain no timestamps.

## 3. Coordinated inauthentic behaviour (CIB) indicators

The indicators are screening heuristics. They point to cases for qualitative analysis and are not evidence of inauthenticity.

| Indicator | Operationalisation | Parameters |
|---|---|---|
| Near-duplicate content | MinHash/LSH on word 3-grams of normalised text; cluster of ≥ N distinct accounts | threshold 0.8, N=3 |
| Co-retweeting | pairs of accounts retweeting the same post within Δt seconds, ≥ k times | Δt=60, k=3 |
| Synchrony | Jaccard similarity of sets of one-minute activity buckets | ≥0.5, ≥20 posts |
| Account creation dates | days on which ≥ M accounts present in the corpus were created | M=5 |

Alternative explanations to consider: editorial schedules, official campaigns, automated news accounts, a shared moment of an event (stimulus effect).

## 4. Text analysis

Normalisation replaces URLs, mentions and emoji with the tokens `<URL>`, `<USER>` and `<EMOJI>`. Language is taken from X's `lang` field and, independently, from the Lingua detector. Embeddings are computed with the `intfloat/multilingual-e5-base` model using the `passage:` prefix. Topics are identified with BERTopic, with a minimum topic size of [15]. Using the same model on corpora from other platforms (e.g. Telegram) keeps results comparable. Topic labels are assigned by the researcher based on keywords and example posts.

## 5. Ethics and law

**X Terms of Service.** The X Terms of Service prohibit automated data collection without the platform's consent. This risk should be disclosed to the ethics committee, together with a justification of public interest and proportionality, and in the limitations section of publications. Secondary accounts may be suspended.

**Legal alternative.** Article 40(12) of the Digital Services Act ([Regulation (EU) 2022/2065](https://eur-lex.europa.eu/eli/reg/2022/2065/oj)) obliges very large online platforms to give eligible researchers access to publicly accessible data. Access to non-public data is granted under Article 40(4) and (8), through the Digital Services Coordinator. It is worth submitting an application in parallel and describing this route in the methodology. Check the current status of the Digital Services Coordinator designation in your country.

**GDPR.** Personal data, including usernames and post contents, is processed for research purposes under Article 6(1)(e) or (f), with the safeguards of Article 89 ([Regulation (EU) 2016/679](https://eur-lex.europa.eu/eli/reg/2016/679/oj)). Content revealing political opinions is a special category of data under Article 9, and its processing relies on Article 9(2)(e) or (j). Measures applied:
- **Pseudonymisation:** HMAC-SHA256 with a secret salt stored separately (`XC_SALT`). The exception is an explicit list of public accounts (`privacy.public_accounts`): institutions and public officials speaking in that capacity.
- **Data minimisation:** analyses use pseudonymised exports, and raw data is deleted after [365] days (`purge-raw`).
- **Sharing:** only the `tweet_ids.txt` file is shared publicly (dehydration). Other researchers rebuild the dataset from it, and posts deleted by their authors are not restored.
- **Quoting:** paraphrase posts by private individuals in publications, because a verbatim quote enables identification through search engines.

## 6. Data management plan (template)

| Element | Description |
|---|---|
| Data types | Posts, account metadata, relations, media (hashes), metrics over time; JSONL/JSON/CSV/GEXF formats |
| Volume | [estimate] |
| Storage | Encrypted disk [BitLocker/VeraCrypt]; backup [location]; access: [people] |
| Pseudonymisation key | Stored separately from the data [password manager], destroyed after [date] |
| Versioning | `freeze` with SHA-256 checksums for each analytical version |
| Retention | Raw responses: [365] days; pseudonymised data: [period required by the institution] |
| Sharing | ID list + code + YAML configuration in a repository [Zenodo/OSF] |
| Ethics approval | [committee decision number] |

## 7. Community Notes

Public note dumps are downloaded manually from [Community Notes – Download data](https://x.com/i/communitynotes/download-data). The `notes` command joins them with the corpus by `tweetId`. The note status (e.g. `CURRENTLY_RATED_HELPFUL`) comes from the `noteStatusHistory` file.
