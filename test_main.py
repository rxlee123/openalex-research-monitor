import asyncio
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
import main as m


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize(
    "index,expected",
    [
        (None, None),
        ({}, None),
        ([], None),
        ("bad", None),
        ({"Hello": [0], "world": [1]}, "Hello world"),
        ({"later": [9], "first": [0]}, "first later"),
        ({"x": [0, 0], "y": [0, 1]}, "x y"),
        ({"a": [-1, False, None, "1", 1.1]}, None),
        ({"": [0], "ok": [2]}, "ok"),
        ({"a": "bad", "b": [1]}, "b"),
        ({" a ": [0], "b": [10000000]}, "a b"),
        ({"a": [True, 0], "b": [1]}, "a b"),
        ({7: [0], "b": [1]}, "b"),
    ],
)
def test_abstract(index, expected):
    assert m.abstract(index) == expected


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {"maxResults": 0},
        {"maxResults": 501},
        {"maxResults": True},
        {"maxResults": 3.5},
        {"maxResults": "10"},
        {"openAccessOnly": 1},
        {"includeAbstract": "true"},
        {"sortBy": "nonsense"},
        {"sortBy": "relevance_score:desc"},
        {"query": ""},
        {"query": None},
        {"publishedAfter": "2024-02-30"},
        {"publishedBefore": "2024-2-03"},
        {"publishedAfter": "2025-01-01", "publishedBefore": "2024-01-01"},
        {"publishedAfter": 2024},
        {"minCitations": -1},
        {"minCitations": True},
        {"minCitations": 0.5},
        {"workTypes": "article"},
        {"workTypes": ["bogus"]},
        {"workTypes": [{}]},
        {"institutionCountry": "USA"},
        {"institutionCountry": "ZZ"},
        {"institutionCountry": None},
    ],
)
def test_invalid(data):
    with pytest.raises(ValueError):
        m.parameters(data)


def test_defaults():
    params, limit = m.parameters({})
    assert limit == 25 and params["per_page"] == 25 and params["cursor"] == "*"
    assert params["mailto"] == "rxlee2017@gmail.com"
    assert "abstract_inverted_index" in params["select"]
    assert "filter" not in params


def test_filters():
    params, _ = m.parameters(
        dict(
            query=" x ",
            publishedAfter="2024-01-01",
            publishedBefore="2024-12-31",
            openAccessOnly=True,
            minCitations=0,
            workTypes=["article", "review", "article"],
            institutionCountry="us",
            includeAbstract=False,
            maxResults=500,
        )
    )
    assert (
        params["filter"]
        == "from_publication_date:2024-01-01,to_publication_date:2024-12-31,is_oa:true,cited_by_count:>0,type:article|review,institutions.country_code:US"
    )
    assert params["search"] == "x" and params["per_page"] == 100
    assert "abstract_inverted_index" not in params["select"]


@pytest.mark.parametrize(
    "data,expected",
    [
        ({"publishedAfter": "2024-02-29"}, "from_publication_date:2024-02-29"),
        ({"publishedBefore": "2025-01-01"}, "to_publication_date:2025-01-01"),
        ({"minCitations": 10}, "cited_by_count:>10"),
        ({"workTypes": ["preprint"]}, "type:preprint"),
        ({"institutionCountry": "GB"}, "institutions.country_code:GB"),
    ],
)
def test_individual_filters(data, expected):
    assert m.parameters(data)[0]["filter"] == expected


def test_relevance():
    assert (
        m.parameters({"query": "x", "sortBy": "relevance_score:desc"})[0]["sort"]
        == "relevance_score:desc"
    )


def work(num=1):
    return dict(
        id=f"https://openalex.org/W{num}",
        title="Paper",
        abstract_inverted_index={"Test": [0]},
        open_access={"is_oa": True, "oa_status": "gold"},
        best_oa_location={"pdf_url": "https://x/pdf"},
        primary_location={
            "landing_page_url": "https://x",
            "source": {"display_name": "Journal"},
        },
        authorships=[
            {
                "author": {"display_name": "A", "orcid": "id"},
                "institutions": [{"display_name": "MIT"}],
            }
        ],
        topics=[{"display_name": str(i)} for i in range(5)],
        funders=[{"display_name": "NIH"}],
        awards=[{"funder_display_name": "NIH"}, {"funder_display_name": "NSF"}],
        referenced_works_count=10,
    )


def test_normalize():
    row = m.normalize(work())
    assert row["authors"] == [{"name": "A", "orcid": "id", "institutions": ["MIT"]}]
    assert row["topics"] == ["0", "1", "2"] and row["funders"] == ["NIH", "NSF"]
    assert row["abstract"] == "Test" and row["referencedWorksCount"] == 10
    assert row["openAccessPdfUrl"] == "https://x/pdf" and row["venueName"] == "Journal"
    assert m.normalize(work(), False)["abstract"] is None


@pytest.mark.parametrize(
    "field",
    [
        "open_access",
        "best_oa_location",
        "primary_location",
        "authorships",
        "topics",
        "funders",
        "awards",
        "abstract_inverted_index",
    ],
)
def test_malformed_nested(field):
    value = work()
    value[field] = "malformed"
    assert m.normalize(value)["openAlexId"] == value["id"]


def test_pdf_requires_open():
    value = work()
    value["best_oa_location"] = None
    value["primary_location"] = {"pdf_url": "closed", "is_oa": False}
    assert m.normalize(value)["openAccessPdfUrl"] is None
    value["primary_location"]["is_oa"] = True
    assert m.normalize(value)["openAccessPdfUrl"] == "closed"


async def collect(handler, data=None):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return [row async for row in m.works(client, data or {"maxResults": 3})]


def test_cursor_dedup():
    calls = []

    def handler(req):
        cursor = req.url.params["cursor"]
        calls.append(cursor)
        return httpx.Response(
            200,
            json={
                "meta": {"next_cursor": "next" if cursor == "*" else None},
                "results": [work(1), work(2)]
                if cursor == "*"
                else [work(2), work(3), work(4)],
            },
        )

    rows = run(collect(handler))
    assert len(rows) == 3 and calls == ["*", "next"]


def test_repeat_cursor():
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(
            200, json={"meta": {"next_cursor": "*"}, "results": [work()]}
        )

    assert len(run(collect(handler))) == 1 and len(calls) == 1


def test_bad_rows():
    def handler(req):
        return httpx.Response(
            200, json={"meta": {}, "results": [None, [], {}, {"id": "bad"}, work()]}
        )

    assert len(run(collect(handler))) == 1


@pytest.mark.parametrize(
    "payload",
    [None, [], {}, {"meta": {}, "results": None}, {"meta": None, "results": []}],
)
def test_bad_page(payload):
    with pytest.raises(ValueError):
        run(collect(lambda req: httpx.Response(200, json=payload)))


def test_empty():
    assert (
        run(
            collect(
                lambda req: httpx.Response(
                    200, json={"meta": {"next_cursor": "x"}, "results": []}
                )
            )
        )
        == []
    )


@pytest.mark.parametrize("code", [429, 500, 502, 503])
def test_retry(code, monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(m.asyncio, "sleep", sleep)
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(
            code if len(calls) == 1 else 200,
            headers={"Retry-After": "3"},
            json={"meta": {}, "results": [work()]},
        )

    assert len(run(collect(handler))) == 1 and len(calls) == 2
    sleep.assert_awaited_once_with(3)


def test_exhaustion(monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(m.asyncio, "sleep", sleep)
    with pytest.raises(httpx.HTTPStatusError):
        run(collect(lambda req: httpx.Response(503)))
    assert [c.args[0] for c in sleep.await_args_list] == [1, 2, 4, 8]


def test_no_retry_400(monkeypatch):
    sleep = AsyncMock()
    monkeypatch.setattr(m.asyncio, "sleep", sleep)
    with pytest.raises(httpx.HTTPStatusError):
        run(collect(lambda req: httpx.Response(400)))
    sleep.assert_not_awaited()


def test_transport_retry(monkeypatch):
    monkeypatch.setattr(m.asyncio, "sleep", AsyncMock())
    calls = []

    def handler(req):
        calls.append(req)
        if len(calls) == 1:
            raise httpx.ConnectError("offline")
        return httpx.Response(200, json={"meta": {}, "results": [work()]})

    assert len(run(collect(handler))) == 1 and len(calls) == 2


async def stream():
    for i in range(3):
        yield m.normalize(work(i))


def actor(model="PAY_PER_EVENT", remaining=None, charged=1):
    manager = Mock()
    manager.get_pricing_info.return_value = NS(pricing_model=model)
    manager.calculate_max_event_charge_count_within_limit.return_value = remaining
    return NS(
        get_charging_manager=lambda: manager,
        charge=AsyncMock(return_value=NS(charged_count=charged)),
        push_data=AsyncMock(),
    )


@pytest.mark.parametrize(
    "model", [None, "FREE", "FLAT_PRICE", "PRICE_PER_DATASET_ITEM"]
)
def test_unpriced(model):
    a = actor(model, remaining=0, charged=0)
    run(m.deliver(a, stream()))
    assert a.push_data.await_count == 3
    a.charge.assert_not_awaited()
    a.get_charging_manager().calculate_max_event_charge_count_within_limit.assert_not_called()


def test_ppe():
    a = actor()
    run(m.deliver(a, stream()))
    assert a.push_data.await_count == 3 and a.charge.await_count == 3
    assert a.charge.await_args_list[0].kwargs == {"count": 1, "idempotency_key": "W0"}


@pytest.mark.parametrize("remaining,charged", [(0, 1), (1, 0)])
def test_ppe_stops(remaining, charged):
    a = actor(remaining=remaining, charged=charged)
    run(m.deliver(a, stream()))
    a.push_data.assert_not_awaited()


def test_schema():
    schema = json.loads(Path(".actor/input_schema.json").read_text())
    assert "enum" not in schema["properties"]["workTypes"]["items"]
    dataset = json.loads(Path(".actor/dataset_schema.json").read_text())
    assert dataset["views"]["works"]["transformation"]["fields"] == list(
        m.normalize(work())
    )
    ppe = json.loads(Path(".actor/pay_per_event.json").read_text())
    assert (
        ppe["pricingPerEvent"]["actorChargeEvents"]["work-found"]["eventPriceUsd"]
        == 0.003
    )
