# OpenAlex Research Paper, Citation & Funding Monitor

**[Run Live on Apify Store](https://apify.com/rannyx/openalex-research-monitor)**

[apify_monitor_client.py](https://gist.github.com/rxlee123/dc73348be760a32b989b89b13afc5f38) — zero-dependency diff alerts for all five live monitors.

Use the [Apify PPE cost calculator](https://rxlee123.github.io/tools/apify-ppe-roi-calculator.html) to estimate monthly fees from works per run and your schedule.

Find scholarly works in [OpenAlex](https://openalex.org/) and export one dataset row per unique OpenAlex work. Use a scheduled Apify run for a reading list, a citation snapshot, or an n8n workflow that tracks institutional research. This Actor collects metadata, not PDF contents.

## Example: recent open access papers

```json
{
  "query": "\"model context protocol\"",
  "publishedAfter": "2025-01-01",
  "openAccessOnly": true,
  "workTypes": ["article", "preprint", "review"],
  "sortBy": "publication_date:desc",
  "includeAbstract": true,
  "maxResults": 25
}
```

For a broader search, omit the embedded double quotes. OpenAlex can match words anywhere in the title, abstract or indexed full text; papers with many citations may be only loosely related. Use `relevance_score:desc` with a query to prioritize relevance.

## Inputs

All fields are optional. Omit filters you don't need. Filters are combined with AND; work types use OR.

| Field | Meaning |
|---|---|
| `query` | OpenAlex search expression. Without it, only filters apply. |
| `publishedAfter`, `publishedBefore` | Inclusive publication dates, `YYYY-MM-DD`. |
| `openAccessOnly` | Default `false`. An open work may not have a direct PDF URL. |
| `minCitations` | Strictly **more than** this nonnegative count. Use `9` for at least 10 citations. Omit to include uncited works. |
| `workTypes` | Array of OpenAlex types such as `article`, `preprint`, `review`, `dataset` or `book`. |
| `institutionCountry` | Two-letter ISO country of at least one affiliated institution, e.g. `US`, `GB`, `CN`. |
| `sortBy` | `cited_by_count:desc` (default), `publication_date:desc` or `relevance_score:desc` (requires `query`). |
| `includeAbstract` | Default `true`. Reconstructs words in position order. Set to `false` to skip fetching the index. |
| `maxResults` | 1–500, default 25. A cap, not a guarantee. |

## Dataset and monitoring

Use JSON export to retain nested values. Each row has `openAlexId`, `doi`, `title`, `publicationDate`, `publicationYear`, `type`, `citedByCount`, `isOpenAccess`, `oaStatus`, `openAccessPdfUrl`, `landingPageUrl`, `venueName`, `authors` (name, ORCID and institution names), `topics` (up to three), `funders` (reported names), `abstract` and `referencedWorksCount`. Missing values can be null or empty lists. Abstracts are null when unavailable or disabled. Funding names are not award amounts. OpenAlex can truncate long author lists.

Each run is a fresh snapshot. Save `openAlexId` and `citedByCount` externally and compare successive snapshots for alerts. Different versions can have different IDs. A paper dropping out of a capped list does not mean it was withdrawn.

## Data and pricing

Uses the [OpenAlex Works API](https://developers.openalex.org/) without a key, with a contact email. Anonymous requests share an IP-based allowance; email does not increase that allowance. Rate limits and server errors are retried up to four times; persistent errors fail the run. Cite original papers and check rights before reusing abstracts or linked material. The MIT license covers this software, not third-party content. Not affiliated with OpenAlex.

Apify Store event: `work-found` at $0.003 per unique work per run ($3 per 1,000). The Actor charges events only under active pay-per-event pricing. Other runs skip event charging. Check the live platform listing for applicable prices and usage costs.

## Development

Use Python 3.12. Install `pip install -r requirements.txt pytest` in a virtual environment, then run `python -m pytest -q`. The tests mock network and billing. For a live local run, save the input JSON to `storage/key_value_stores/default/INPUT.json` and run `python -m main`.


Project site: https://rxlee123.github.io/
