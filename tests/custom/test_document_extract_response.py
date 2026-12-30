import typing

import httpx
import pytest

from groundx import AsyncGroundX, GroundX
from groundx.core.http_response import AsyncHttpResponse, HttpResponse
from groundx.core.request_options import RequestOptions
from groundx.errors import BadRequestError, UnauthorizedError

EXTRACTION_RESULTS = [
    pytest.param({}, id="empty-object"),
    pytest.param(
        {"statement": {"total": "12.30", "missing": None}, "charges": [{"amount": 12.3}]},
        id="nested-object",
    ),
    pytest.param([], id="empty-rows"),
    pytest.param(
        [
            {"statement": {"id": "123"}, "charges": [{"amount": 17}]},
            {"statement": {"id": "123"}, "charges": [{"amount": 12}]},
        ],
        id="combined-pdf",
    ),
    pytest.param(
        [{"amount": "12.30", "missing": None}, {"amount": -2.5, "details": {"printed": True}}],
        id="rows",
    ),
]


@pytest.mark.parametrize("payload", EXTRACTION_RESULTS)
@pytest.mark.parametrize("raw", [False, True], ids=["data", "raw-response"])
def test_get_extract_preserves_object_or_rows(payload: typing.Any, raw: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/v1/ingest/document/extract/document-1"
        return httpx.Response(200, json=payload)

    with httpx.Client(transport=httpx.MockTransport(handler)) as httpx_client:
        client = GroundX(api_key="test-key", base_url="https://api.test", httpx_client=httpx_client)
        if raw:
            response = client.documents.with_raw_response.get_extract(document_id="document-1")
            assert response.status_code == 200
            result = response.data
        else:
            result = client.documents.get_extract(document_id="document-1")

    assert type(result) is type(payload)
    assert result == payload


@pytest.mark.parametrize("payload", EXTRACTION_RESULTS)
@pytest.mark.parametrize("raw", [False, True], ids=["data", "raw-response"])
async def test_async_get_extract_preserves_object_or_rows(payload: typing.Any, raw: bool) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/v1/ingest/document/extract/document-1"
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as httpx_client:
        client = AsyncGroundX(api_key="test-key", base_url="https://api.test", httpx_client=httpx_client)
        if raw:
            response = await client.documents.with_raw_response.get_extract(document_id="document-1")
            assert response.status_code == 200
            result = response.data
        else:
            result = await client.documents.get_extract(document_id="document-1")

    assert type(result) is type(payload)
    assert result == payload


@pytest.mark.parametrize("status,error", [(400, BadRequestError), (401, UnauthorizedError)])
def test_get_extract_preserves_errors(status: int, error: typing.Type[Exception]) -> None:
    payload = {"message": "request rejected"}
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, json=payload))
    ) as httpx_client:
        client = GroundX(api_key="test-key", base_url="https://api.test", httpx_client=httpx_client)
        with pytest.raises(error) as caught:
            client.documents.get_extract(document_id="document-1")
    assert typing.cast(typing.Any, caught.value).body == payload


@pytest.mark.parametrize("status,error", [(400, BadRequestError), (401, UnauthorizedError)])
async def test_async_get_extract_preserves_errors(status: int, error: typing.Type[Exception]) -> None:
    payload = {"message": "request rejected"}
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, json=payload))
    ) as httpx_client:
        client = AsyncGroundX(api_key="test-key", base_url="https://api.test", httpx_client=httpx_client)
        with pytest.raises(error) as caught:
            await client.documents.get_extract(document_id="document-1")
    assert typing.cast(typing.Any, caught.value).body == payload


def test_get_xray_preserves_document_ranges() -> None:
    parts = [
        {"firstPage": 2, "lastPage": 3, "firstChunk": 1, "chunkCount": 4},
        {"firstPage": 4, "lastPage": 6, "firstChunk": 5, "chunkCount": 3},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/ingest/document/xray/document-1"
        return httpx.Response(200, json={"documentParts": parts})

    with httpx.Client(transport=httpx.MockTransport(handler)) as httpx_client:
        client = GroundX(api_key="test-key", base_url="https://api.test", httpx_client=httpx_client)
        xray = client.documents.get_xray(document_id="document-1")

    assert xray.model_dump(by_alias=True, exclude_none=True)["documentParts"] == parts


@pytest.mark.parametrize("use_async", [False, True])
async def test_document_parquet_downloads(use_async: bool) -> None:
    data = b"PAR1\xff\x00PAR1"
    options: RequestOptions = {"additional_headers": {"X-Test": "download"}}
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-API-Key"] == "test-key"
        assert request.headers["Accept"] == "application/octet-stream"
        assert request.url.params["format"] == "parquet"
        paths.append(request.url.path)
        if request.url.path.endswith("/missing"):
            return httpx.Response(401, json={"message": "unauthorized"})
        assert request.headers["X-Test"] == "download"
        return httpx.Response(200, content=data, headers={"Content-Type": "application/vnd.apache.parquet"})

    transport = httpx.MockTransport(handler)
    responses: tuple[AsyncHttpResponse[bytes] | HttpResponse[bytes], ...]
    if use_async:
        async with httpx.AsyncClient(transport=transport) as http:
            client = AsyncGroundX(api_key="test-key", httpx_client=http)
            assert await client.documents.get_xray("doc", format="parquet", request_options=options) == data
            assert await client.documents.get_extract("doc", format="parquet", request_options=options) == data
            raw = client.documents.with_raw_response
            responses = (
                await raw.get_xray("doc", format="parquet", request_options=options),
                await raw.get_extract("doc", format="parquet", request_options=options),
            )
            with pytest.raises(UnauthorizedError) as error:
                await client.documents.get_extract("missing", format="parquet")
    else:
        with httpx.Client(transport=transport) as sync_http:
            sync = GroundX(api_key="test-key", httpx_client=sync_http)
            assert sync.documents.get_xray("doc", format="parquet", request_options=options) == data
            assert sync.documents.get_extract("doc", format="parquet", request_options=options) == data
            sync_raw = sync.documents.with_raw_response
            responses = (
                sync_raw.get_xray("doc", format="parquet", request_options=options),
                sync_raw.get_extract("doc", format="parquet", request_options=options),
            )
            with pytest.raises(UnauthorizedError) as error:
                sync.documents.get_extract("missing", format="parquet")
    for response in responses:
        assert response.data == data
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/vnd.apache.parquet"
    assert error.value.body == {"message": "unauthorized"}
    assert paths == [
        "/api/v1/ingest/document/xray/doc",
        "/api/v1/ingest/document/extract/doc",
        "/api/v1/ingest/document/xray/doc",
        "/api/v1/ingest/document/extract/doc",
        "/api/v1/ingest/document/extract/missing",
    ]
