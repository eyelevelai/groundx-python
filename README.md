# GroundX Python Library

[![fern shield](https://img.shields.io/badge/%F0%9F%8C%BF-Built%20with%20Fern-brightgreen)](https://buildwithfern.com?utm_source=github&utm_medium=github&utm_campaign=readme&utm_source=https%3A%2F%2Fgithub.com%2Feyelevelai%2Fgroundx-python)
[![pypi](https://img.shields.io/pypi/v/groundx)](https://pypi.python.org/pypi/groundx)

The GroundX Python library provides convenient access to the GroundX API from Python.

## Documentation

API reference documentation is available [here](https://docs.eyelevel.ai/reference).

## Installation

```sh
pip install groundx
```

## Reference

A full reference for this library is available [here](https://github.com/eyelevelai/groundx-python/blob/main/reference.md).

## Usage

Instantiate and use the client with the following:

```python
from groundx import Document, GroundX

client = GroundX(
    api_key="YOUR_API_KEY",
)

client.ingest(
    documents=[
        Document(
            bucket_id=1234,
            file_name="my_file1.txt",
            file_type="txt",
            file_path="https://my.source.url.com/file1.txt",
        )
    ],
)
```

## Extraction Workflows

Create or update an extraction workflow directly from a YAML file:

```python
from groundx import GroundX

client = GroundX(api_key="YOUR_API_KEY")

workflow = client.create_extraction_workflow(
    path="statement.yaml",
    name="statement extraction",
)

client.update_extraction_workflow(
    workflow.workflow.workflow_id,
    path="statement.yaml",
    name="statement extraction",
)
```

The SDK sends the YAML unchanged. GroundX validates and compiles it.

Server workflow metadata readback requires the extract extra:

```sh
pip install "groundx[extract]"
```

Load an existing workflow when you need its compiled extraction metadata:

```python
existing = client.load_extraction_definition_from_workflow("workflow-id")
```

For create and update, pass exactly one of `path=...` or `yaml_text=...`.
Compiled definitions, mappings, and prepared objects are not authoring inputs.

Workflow assignment is still explicit. After creating a workflow, assign it to a
bucket, group, or account with the normal workflow API.

### Combined PDFs

On deployments that support [combined PDF workflows](https://docs.groundx.ai/documentation/guides/extract-data-from-documents#split-a-combined-pdf),
both steps are off by default. Add `doc-classify` under `workflow.steps` to
check a multi-page PDF. Add `doc-split` with the documented condition to
process each confirmed document separately.

```python
result = client.documents.get_extract(document_id)
parts = client.documents.get_xray(document_id).document_parts
```

For a confirmed split, `result` contains one object per document in page
order. Other workflows can return a flat array of rows. Use `parts` to tell
them apart. Each part gives the original page range and its chunk offsets.

For local extraction, call `xray.select(part.first_page)` on the
`XRayDocument` returned by `download()` to load just that document.

`XRayDocument.get_extract()` returns diagnostic X-Ray data. For a combined
parent, `Document.load_xray`, `reassemble_custom_outputs` and
`reassemble_custom_outputs_from_xray` raise `ValueError`. Use
`client.documents.get_extract(document_id)` for the saved results.

## Async Client

The SDK also exports an `async` client so that you can make non-blocking calls to our API.

```python
import asyncio

from groundx import AsyncGroundX, Document

client = AsyncGroundX(
    api_key="YOUR_API_KEY",
)

async def main() -> None:
    await client.ingest(
        documents=[
            Document(
                bucket_id=1234,
                file_name="my_file1.txt",
                file_type="txt",
                file_path="https://my.source.url.com/file1.txt",
            )
        ],
    )

asyncio.run(main())
```

## Exception Handling

When the API returns a non-success status code (4xx or 5xx response), a subclass of the following error
will be thrown.

```python
from groundx.core.api_error import ApiError

try:
    client.ingest(...)
except ApiError as e:
    print(e.status_code)
    print(e.body)
```

## Advanced

### Retries

The SDK is instrumented with automatic retries with exponential backoff. A request will be retried as long
as the request is deemed retriable and the number of retry attempts has not grown larger than the configured
retry limit (default: 2).

A request is deemed retriable when any of the following HTTP status codes is returned:

- [408](https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/408) (Timeout)
- [429](https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/429) (Too Many Requests)
- [5XX](https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500) (Internal Server Errors)

Use the `max_retries` request option to configure this behavior.

```python
client.ingest(..., request_options={
    "max_retries": 1
})
```

### Timeouts

The SDK defaults to a 60 second timeout. You can configure this with a timeout option at the client or request level.

```python

from groundx import GroundX

client = GroundX(
    ...,
    timeout=20.0,
)


# Override timeout for a specific method
client.ingest(..., request_options={
    "timeout_in_seconds": 1
})
```

### Custom Client

You can override the `httpx` client to customize it for your use-case. Some common use-cases include support for proxies
and transports.
```python
import httpx
from groundx import GroundX

client = GroundX(
    ...,
    httpx_client=httpx.Client(
        proxies="http://my.test.proxy.example.com",
        transport=httpx.HTTPTransport(local_address="0.0.0.0"),
    ),
)
```

## Contributing

While we value open-source contributions to this SDK, this library is generated programmatically.
Additions made directly to this library would have to be moved over to our generation code,
otherwise they would be overwritten upon the next generated release. Feel free to open a PR as
a proof of concept, but know that we will not be able to merge it as-is. We suggest opening
an issue first to discuss with us!

For changes to the hand-written extraction code and its tests, see the [contributor guide](CONTRIBUTING.md#extraction-fixture-replay).

On the other hand, contributions to the README are always very welcome!

## Protected files

Requires a compatible SDK and an API deployment with file access enabled. Source
schemas or generated methods alone do not establish deployment availability.

```python
import os
from groundx import GroundX, Document, FileAccessPolicy

client = GroundX(api_key=os.environ["GROUNDX_API_KEY"])
bucket = client.buckets.create(
    name="private-documents",
    file_access=FileAccessPolicy(mode="protected"),
)
client.ingest(documents=[Document(
    bucket_id=bucket.bucket.bucket_id,
    file_path="./contract.pdf",
    file_access=FileAccessPolicy(mode="protected", url_ttl_seconds=120),
)])
```

Initial policies are optional; omitted/null inherits account/bucket settings.
The sync and async ingest helpers request upload URLs from the configured
GroundX API for every local file, public or protected. On-prem uploads use that
installation's storage and do not contact the hosted upload service. A failed
upload request stops ingestion without a public fallback. Each initial file
policy is checked by upload admission before bytes are sent. Directory ingest
accepts `file_access` for every file in that call.

Upload grants allow PUT for at most fifteen minutes. They do not expire an
already uploaded public file or prevent its later ingestion. Protected source
reservations must reach ingest before their deadline; the API rejects expired
reservations. Retry those files with a smaller batch. The helpers check each
grant before PUT and return ingest errors without renewing or splitting a batch.

Deploy the bucket upload endpoint before adopting these helpers. Existing
integrations can explicitly set `upload_api` to keep the legacy broker protocol
for public files. An override is rejected for inherited or requested protection.

Later policy changes require the current revision. Stable protected URLs need
current API authentication and have no age-based expiry. `documents.file_link`
issues a finite bearer link that can be forwarded until expiry; later key/policy
changes do not revoke it. Keep native signatures intact and API keys server-side.
Fern owns the human API guide. The Studio Harness API/MCP file-access references
cover asset selectors, private upload, refresh and on-prem use.
