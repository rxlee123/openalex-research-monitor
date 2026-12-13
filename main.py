"""OpenAlex works → Apify dataset."""

import asyncio
import re
from datetime import date

import httpx
import pycountry
from apify import Actor

URL = "https://api.openalex.org/works"
EVENT = "work-found"
TYPES = set(
    "article book book-chapter book-series book-set dataset dissertation editorial erratum grant letter libguides monograph other paratext peer-review posted-content preprint proceedings proceedings-article proceedings-series reference-book reference-entry report report-series review standard standard-series supplementary-material".split()
)
SORTS = ("cited_by_count:desc", "publication_date:desc", "relevance_score:desc")
FIELDS = "id,doi,title,publication_date,publication_year,type,cited_by_count,open_access,best_oa_location,primary_location,authorships,topics,funders,awards,referenced_works_count"


def parameters(data):
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    limit = data.get("maxResults", 25)
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("maxResults must be an integer from 1 to 500")
    for key in ("openAccessOnly", "includeAbstract"):
        if key in data and type(data[key]) is not bool:
            raise ValueError(f"{key} must be a boolean")
    sort = data.get("sortBy", SORTS[0])
    if sort not in SORTS:
        raise ValueError("Unsupported sortBy")
    params = dict(
        mailto="rxlee2017@gmail.com",
        sort=sort,
        cursor="*",
        per_page=min(100, limit),
        select=FIELDS,
    )
    if data.get("includeAbstract", True):
        params["select"] += ",abstract_inverted_index"
    if "query" in data:
        query = data["query"]
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Provide a nonempty query or omit it")
        params["search"] = query.strip()
    elif sort == SORTS[2]:
        raise ValueError("Relevance sorting requires a query")
    filters = []
    for key, prefix in [("publishedAfter", "from"), ("publishedBefore", "to")]:
        if key in data:
            value = data[key]
            if not isinstance(value, str) or not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value
            ):
                raise ValueError(f"{key} requires YYYY-MM-DD")
            filters.append(f"{prefix}_publication_date:{date.fromisoformat(value)}")
    if data.get("publishedAfter", "") > data.get("publishedBefore", "9999-12-31"):
        raise ValueError("Reversed publication dates")
    if data.get("openAccessOnly"):
        filters.append("is_oa:true")
    if "minCitations" in data:
        count = data["minCitations"]
        if type(count) is not int or count < 0:
            raise ValueError("minCitations requires a nonnegative integer")
        filters.append(f"cited_by_count:>{count}")
    types = data.get("workTypes", [])
    if not isinstance(types, list) or any(
        not isinstance(t, str) or t not in TYPES for t in types
    ):
        raise ValueError("Expected a list of OpenAlex work types")
    if types:
        filters.append("type:" + "|".join(dict.fromkeys(types)))
    if "institutionCountry" in data:
        code = data["institutionCountry"]
        if (
            not isinstance(code, str)
            or not re.fullmatch("[a-zA-Z]{2}", code)
            or not pycountry.countries.get(alpha_2=code.upper())
        ):
            raise ValueError("Expected ISO-3166 alpha-2 country")
        filters.append("institutions.country_code:" + code.upper())
    if filters:
        params["filter"] = ",".join(filters)
    return params, limit


def abstract(index):
    positions = {}
    if isinstance(index, dict):
        for word, offsets in index.items():
            if isinstance(word, str) and word.strip() and isinstance(offsets, list):
                for offset in offsets:
                    if type(offset) is int and offset >= 0:
                        positions.setdefault(offset, word.strip())
    return " ".join(positions[k] for k in sorted(positions)) or None


def obj(value):
    return value if isinstance(value, dict) else {}


def records(value):
    return (
        [item for item in value if isinstance(item, dict)]
        if isinstance(value, list)
        else []
    )


def text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def names(value, field="display_name"):
    return list(
        dict.fromkeys(n for item in records(value) if (n := text(item.get(field))))
    )


def normalize(work, include=True):
    oa = obj(work.get("open_access"))
    best = obj(work.get("best_oa_location"))
    loc = obj(work.get("primary_location"))
    authors = []
    for entry in records(work.get("authorships")):
        author = obj(entry.get("author"))
        authors.append(
            dict(
                name=text(author.get("display_name"))
                or text(entry.get("raw_author_name")),
                orcid=text(author.get("orcid")),
                institutions=names(entry.get("institutions")),
            )
        )
    funders = (
        names(work.get("funders"))
        + names(work.get("awards"), "funder_display_name")
        + names(work.get("grants"), "funder_display_name")
    )
    return dict(
        openAlexId=work["id"],
        doi=text(work.get("doi")),
        title=text(work.get("title")),
        publicationDate=text(work.get("publication_date")),
        publicationYear=work.get("publication_year"),
        type=text(work.get("type")),
        citedByCount=work.get("cited_by_count"),
        isOpenAccess=oa.get("is_oa"),
        oaStatus=text(oa.get("oa_status")),
        openAccessPdfUrl=text(best.get("pdf_url"))
        or (text(loc.get("pdf_url")) if loc.get("is_oa") else None),
        landingPageUrl=text(loc.get("landing_page_url"))
        or text(best.get("landing_page_url")),
        venueName=text(obj(loc.get("source")).get("display_name")),
        authors=authors,
        topics=names(work.get("topics"))[:3],
        funders=list(dict.fromkeys(funders)),
        abstract=abstract(work.get("abstract_inverted_index")) if include else None,
        referencedWorksCount=work.get("referenced_works_count"),
    )


async def page(client, params):
    for attempt in range(5):
        delay = 2**attempt
        try:
            response = await client.get(URL, params=params)
            if attempt == 4 or (
                response.status_code != 429 and response.status_code < 500
            ):
                response.raise_for_status()
                payload = response.json()
                if not isinstance(obj(payload).get("results"), list) or not isinstance(
                    payload.get("meta"), dict
                ):
                    raise ValueError("Invalid OpenAlex page")
                return payload
            after = response.headers.get("Retry-After", "")
            if after.isdecimal():
                delay = max(delay, min(60, int(after)))
        except httpx.TransportError:
            if attempt == 4:
                raise
        await asyncio.sleep(delay)


async def works(client, data):
    params, limit = parameters(data)
    seen, cursors = set(), set()
    while params["cursor"] not in cursors:
        cursors.add(params["cursor"])
        payload = await page(client, params)
        for work in records(payload["results"]):
            key = work.get("id")
            if (
                not isinstance(key, str)
                or not re.fullmatch(r"https://openalex.org/W[0-9]+", key)
                or key in seen
            ):
                continue
            seen.add(key)
            yield normalize(work, data.get("includeAbstract", True))
            if len(seen) == limit:
                return
        cursor = text(payload["meta"].get("next_cursor"))
        if not cursor or not payload["results"]:
            return
        params["cursor"] = cursor


async def deliver(actor, rows):
    manager = actor.get_charging_manager()
    paid = manager.get_pricing_info().pricing_model == "PAY_PER_EVENT"
    async for row in rows:
        if paid:
            if manager.calculate_max_event_charge_count_within_limit(EVENT) == 0:
                break
            result = await actor.charge(
                EVENT, count=1, idempotency_key=row["openAlexId"].split("/")[-1]
            )
            if result.charged_count != 1:
                break
        await actor.push_data(row)


async def main():
    async with Actor, httpx.AsyncClient(timeout=40) as client:
        data = await Actor.get_input()
        await deliver(Actor, works(client, {} if data is None else data))


if __name__ == "__main__":
    asyncio.run(main())
