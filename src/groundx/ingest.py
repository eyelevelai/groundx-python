import os
import time
import typing
from pathlib import Path
from typing import Literal, overload
from urllib.parse import urlparse, urlunparse

import httpx
import requests
from .client import AsyncGroundXBase, GroundXBase
from .core.api_error import ApiError
from .core.client_wrapper import AsyncClientWrapper, SyncClientWrapper
from .core.http_response import AsyncHttpResponse, HttpResponse
from .core.jsonable_encoder import encode_path_param
from .core.request_options import RequestOptions
from .csv_splitter import CSVSplitter
from .documents.client import AsyncDocumentsClient, DocumentsClient
from .documents.raw_client import AsyncRawDocumentsClient, RawDocumentsClient
from .documents.types import DocumentsGetExtractResponse
from .errors import BadRequestError, UnauthorizedError
from .types.document import Document
from .types.document_xray import DocumentXray
from .types.file_access_policy import FileAccessPolicy
from .types.ingest_remote_document import IngestRemoteDocument
from .types.ingest_response import IngestResponse
from .types.ingest_status import IngestStatus
from .types.workflow_response import WorkflowResponse
from .workflows.client import AsyncWorkflowsClient, WorkflowsClient
from .workflows.types import WorkflowsGetRequestFormat, WorkflowsGetRequestId
from tqdm import tqdm
from typing_extensions import Unpack

# this is used as the default value for optional parameters
OMIT = typing.cast(typing.Any, ...)


DOCUMENT_TYPE_TO_MIME = {
    "bmp": "image/bmp",
    "gif": "image/gif",
    "heif": "image/heif",
    "hwp": "application/x-hwp",
    "ico": "image/vnd.microsoft.icon",
    "svg": "image/svg",
    "tiff": "image/tiff",
    "webp": "image/webp",
    "txt": "text/plain",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "csv": "text/csv",
    "tsv": "text/tab-separated-values",
    "json": "application/json",
}
MIME_TO_DOCUMENT_TYPE = {v: k for k, v in DOCUMENT_TYPE_TO_MIME.items()}

ALLOWED_SUFFIXES = {f".{k}": v for k, v in DOCUMENT_TYPE_TO_MIME.items()}

CSV_SPLITS = {
    ".csv": True,
}
TSV_SPLITS = {
    ".tsv": True,
}

SUFFIX_ALIASES = {
    ".jfi": "jpg",
    ".jfif": "jpg",
    ".jpe": "jpg",
    ".jpeg": "jpg",
    ".heic": "heif",
    ".tif": "tiff",
    ".md": "txt",
}

MAX_BATCH_SIZE = 50
MIN_BATCH_SIZE = 1
MAX_BATCH_SIZE_BYTES = 50 * 1024 * 1024
UPLOAD_REQUEST_TIMEOUT_SECONDS = 60
UPLOAD_RETRY_ATTEMPTS = 3
UPLOAD_RETRY_BACKOFF_SECONDS = 0.5
HOSTED_URL_HEADER = "gx-hosted-url"


def _import_extraction_workflows() -> typing.Any:
    try:
        from .extract import workflows as extraction_workflows
    except ImportError as exc:
        raise ImportError(
            "Extraction workflow helpers require the extract extra. Install it with `pip install groundx[extract]`."
        ) from exc

    return extraction_workflows


def _select_extraction_definition_loader_source(
    *,
    workflow_id: typing.Any,
    path: typing.Any,
    yaml_text: typing.Any,
    mapping: typing.Any,
    prepared: typing.Any,
    mapping_kind: typing.Optional[str],
    request_options: typing.Optional[RequestOptions],
) -> str:
    yaml_sources = {
        "path": path,
        "yaml_text": yaml_text,
        "mapping": mapping,
        "prepared": prepared,
    }
    if workflow_id is not OMIT:
        if mapping_kind is not None:
            raise ValueError("mapping_kind is only valid when mapping is the selected source")
        return "workflow_id"

    selected = [name for name, value in yaml_sources.items() if value is not OMIT]
    if len(selected) != 1:
        source_names = ", ".join(("workflow_id", *yaml_sources.keys()))
        if not selected:
            raise ValueError(f"expected exactly one source: {source_names}")
        conflicts = ", ".join(selected)
        raise ValueError(f"expected exactly one YAML source from {source_names}; received {conflicts}")
    if mapping_kind is not None and selected[0] != "mapping":
        raise ValueError("mapping_kind is only valid when mapping is the selected source")
    if request_options is not None:
        raise ValueError("request_options is only valid when workflow_id is selected")
    return selected[0]


def _read_authored_extraction_yaml(
    *,
    path: typing.Any = OMIT,
    yaml_text: typing.Any = OMIT,
) -> str:
    selected = [name for name, value in (("path", path), ("yaml_text", yaml_text)) if value is not OMIT]
    if len(selected) != 1:
        if not selected:
            raise ValueError("expected exactly one source: path, yaml_text")
        raise ValueError("expected exactly one source from path, yaml_text; received path, yaml_text")

    if path is not OMIT:
        if not isinstance(path, (str, os.PathLike)):
            raise TypeError("path must be a string or path-like object")
        return Path(os.path.expanduser(os.fspath(path))).read_bytes().decode("utf-8")

    if not isinstance(yaml_text, str):
        raise TypeError("yaml_text must be a string")
    return yaml_text


def get_presigned_url(
    endpoint: str,
    file_name: str,
    file_extension: str,
) -> typing.Dict[str, typing.Any]:
    params = {"name": file_name, "type": file_extension}
    response = requests.get(endpoint, params=params)
    response.raise_for_status()

    return response.json()


def strip_query_params(
    url: str,
) -> str:
    parsed = urlparse(url)
    clean_url = urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))

    return clean_url


def _first_header_value(value: typing.Any) -> typing.Optional[str]:
    if isinstance(value, list) and value:
        first = value[0]
        return first if isinstance(first, str) else None
    if isinstance(value, str):
        return value
    return None


def _header_value(
    headers: typing.Mapping[str, typing.Any],
    name: str,
) -> typing.Optional[str]:
    for key, value in headers.items():
        if key.lower() != name.lower():
            continue
        return _first_header_value(value)
    return None


def _upload_headers_from_presign(
    headers: typing.Any,
) -> typing.Tuple[typing.Dict[str, str], typing.Optional[str]]:
    upload_headers: typing.Dict[str, str] = {}
    hosted_url: typing.Optional[str] = None

    if not isinstance(headers, dict):
        return upload_headers, hosted_url

    for key, value in headers.items():
        if not isinstance(key, str):
            continue

        parsed_value = _first_header_value(value)
        if parsed_value is None:
            continue

        if key.lower() == HOSTED_URL_HEADER:
            hosted_url = parsed_value
            continue

        upload_headers[key] = parsed_value

    return upload_headers, hosted_url


def _put_upload_file(
    upload_url: str,
    file_data: bytes,
    headers: typing.Dict[str, str],
    expires_at: typing.Optional[float] = None,
) -> requests.Response:
    for attempt in range(UPLOAD_RETRY_ATTEMPTS):
        if expires_at is not None and expires_at <= time.time():
            raise ValueError("Upload grant has expired")
        try:
            return requests.put(
                upload_url,
                data=file_data,
                headers=headers,
                timeout=UPLOAD_REQUEST_TIMEOUT_SECONDS,
                allow_redirects=False,
            )
        except requests.RequestException:
            if attempt == UPLOAD_RETRY_ATTEMPTS - 1:
                raise
            time.sleep(UPLOAD_RETRY_BACKOFF_SECONDS * (attempt + 1))

    raise RuntimeError("upload retry loop exited unexpectedly")


def _check_legacy_upload(bucket: typing.Any, policy: typing.Optional[FileAccessPolicy]) -> None:
    effective = bucket.bucket.effective_file_access or bucket.bucket.file_access
    if (effective is not None and effective.mode == "protected") or (policy is not None and policy.mode == "protected"):
        raise ValueError("Protected uploads require the configured GroundX API, without an upload_api override")


def _upload_request_options(request_options: typing.Optional[RequestOptions]) -> RequestOptions:
    options: RequestOptions = {**(request_options or {})}
    body = dict(options.get("additional_body_parameters") or {})
    body.pop("fileAccess", None)
    options["additional_body_parameters"] = body
    return options


def _upload_info(grant: typing.Any) -> typing.Dict[str, typing.Any]:
    target = urlparse(grant.upload_url)
    if target.scheme not in ("http", "https") or not target.hostname or target.username or target.password:
        raise ValueError("Invalid upload target")
    if grant.expires_at.timestamp() <= time.time():
        raise ValueError("Upload reservation has expired")
    if grant.method != "PUT" or not grant.hosted_url:
        raise ValueError("Upload requires an exact PUT grant and hosted URL")
    if any(
        key.lower()
        in ("x-api-key", "authorization", "x-customer-key", "proxy-authorization", "cookie", "host", HOSTED_URL_HEADER)
        for key in grant.headers
    ):
        raise ValueError("Upload headers must not contain GroundX credentials")
    return {
        "URL": grant.upload_url,
        "Method": grant.method,
        "Header": {**grant.headers, HOSTED_URL_HEADER: grant.hosted_url},
    }


def prep_documents(
    documents: typing.Sequence[Document],
) -> typing.Tuple[
    typing.List[IngestRemoteDocument],
    typing.List[Document],
]:
    """
    Process documents and separate them into remote and local documents.
    """
    if not documents:
        raise ValueError("No documents provided for ingestion.")

    def is_valid_local_path(path: str) -> bool:
        expanded_path = os.path.expanduser(path)
        return os.path.exists(expanded_path)

    def is_valid_url(path: str) -> bool:
        try:
            result = urlparse(path)
            return all([result.scheme, result.netloc])
        except ValueError:
            return False

    local_documents: typing.List[Document] = []
    remote_documents: typing.List[IngestRemoteDocument] = []

    for document in documents:
        if not hasattr(document, "file_path"):
            raise ValueError("Each document must have a 'file_path' attribute.")

        if is_valid_url(document.file_path):
            remote_document = IngestRemoteDocument(
                bucket_id=document.bucket_id,
                file_access=document.file_access,
                file_name=document.file_name,
                file_type=document.file_type,
                filter=document.filter,
                process_level=document.process_level,
                search_data=document.search_data,
                source_url=document.file_path,
            )
            remote_documents.append(remote_document)
        elif is_valid_local_path(document.file_path):
            local_documents.append(document)
        else:
            raise ValueError(f"Invalid file path: {document.file_path}")

    return remote_documents, local_documents


def split_doc(file: Path) -> typing.List[Path]:
    if file.is_file() and (file.suffix.lower() in ALLOWED_SUFFIXES or file.suffix.lower() in SUFFIX_ALIASES):
        if file.suffix.lower() in CSV_SPLITS:
            return CSVSplitter(filepath=file).split()
        elif file.suffix.lower() in TSV_SPLITS:
            return CSVSplitter(filepath=file, delimiter="\t").split()
        return [file]
    return []


class _RequestOptions(typing.TypedDict, total=False):
    request_options: RequestOptions | None


class _GetOptions(_RequestOptions, total=False):
    metadata_only: bool | None


def _media_type(response: httpx.Response) -> str:
    return response.headers.get("content-type", "").split(";", 1)[0].strip().lower()


def _error_body(response: httpx.Response) -> typing.Any:
    try:
        return response.json()
    except ValueError:
        return response.text


def _workflow_yaml(response: httpx.Response) -> str:
    if response.status_code == 200 and _media_type(response) in ("application/yaml", "application/x-yaml"):
        return response.text
    raise ApiError(status_code=response.status_code, headers=dict(response.headers), body=_error_body(response))


def _document_parquet(response: httpx.Response) -> bytes:
    if response.status_code == 200 and _media_type(response) == "application/vnd.apache.parquet":
        return response.content
    headers = dict(response.headers)
    if response.status_code == 200:
        raise ApiError(status_code=200, headers=headers, body="Expected a Parquet response")
    body = _error_body(response)
    if response.status_code == 400:
        raise BadRequestError(body=body, headers=headers)
    if response.status_code == 401:
        raise UnauthorizedError(body=body, headers=headers)
    raise ApiError(status_code=response.status_code, headers=headers, body=body)


class _WorkflowsClient(WorkflowsClient):
    # Fern declares WorkflowResponse even when the API returns YAML text.
    @overload  # type: ignore[override]
    def get(self, id: WorkflowsGetRequestId, *, format: Literal["yaml"], **opts: Unpack[_GetOptions]) -> str: ...

    @overload
    def get(
        self, id: WorkflowsGetRequestId, *, format: Literal["json"] | None = None, **opts: Unpack[_GetOptions]
    ) -> WorkflowResponse: ...

    @overload
    def get(
        self, id: WorkflowsGetRequestId, *, format: WorkflowsGetRequestFormat, **opts: Unpack[_GetOptions]
    ) -> WorkflowResponse | str: ...

    def get(
        self,
        id: WorkflowsGetRequestId,
        *,
        format: WorkflowsGetRequestFormat | None = None,
        metadata_only: bool | None = None,
        request_options: RequestOptions | None = None,
    ) -> WorkflowResponse | str:
        """Return stored source text for format="yaml", or the workflow response for JSON."""
        if format != "yaml":
            return super().get(id, format=format, metadata_only=metadata_only, request_options=request_options)
        response = self._raw_client._client_wrapper.httpx_client.request(
            f"v1/workflow/{encode_path_param(id)}",
            method="GET",
            params={"format": format, "metadataOnly": metadata_only},
            request_options=request_options,
        )
        return _workflow_yaml(response)


class _AsyncWorkflowsClient(AsyncWorkflowsClient):
    # Fern declares WorkflowResponse even when the API returns YAML text.
    @overload  # type: ignore[override]
    async def get(self, id: WorkflowsGetRequestId, *, format: Literal["yaml"], **opts: Unpack[_GetOptions]) -> str: ...

    @overload
    async def get(
        self, id: WorkflowsGetRequestId, *, format: Literal["json"] | None = None, **opts: Unpack[_GetOptions]
    ) -> WorkflowResponse: ...

    @overload
    async def get(
        self, id: WorkflowsGetRequestId, *, format: WorkflowsGetRequestFormat, **opts: Unpack[_GetOptions]
    ) -> WorkflowResponse | str: ...

    async def get(
        self,
        id: WorkflowsGetRequestId,
        *,
        format: WorkflowsGetRequestFormat | None = None,
        metadata_only: bool | None = None,
        request_options: RequestOptions | None = None,
    ) -> WorkflowResponse | str:
        """Return stored source text for format="yaml", or the workflow response for JSON."""
        if format != "yaml":
            return await super().get(id, format=format, metadata_only=metadata_only, request_options=request_options)
        response = await self._raw_client._client_wrapper.httpx_client.request(
            f"v1/workflow/{encode_path_param(id)}",
            method="GET",
            params={"format": format, "metadataOnly": metadata_only},
            request_options=request_options,
        )
        return _workflow_yaml(response)


# Fern declares the JSON return type for both formats.
class _RawDocumentsClient(RawDocumentsClient):
    @overload  # type: ignore[override]
    def get_xray(
        self, document_id: str, *, format: Literal["parquet"], **opts: Unpack[_RequestOptions]
    ) -> HttpResponse[bytes]: ...

    @overload
    def get_xray(
        self, document_id: str, *, format: Literal["json"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> HttpResponse[DocumentXray]: ...

    def get_xray(
        self, document_id: str, *, format: Literal["json", "parquet"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> HttpResponse[DocumentXray] | HttpResponse[bytes]:
        if format != "parquet":
            return super().get_xray(document_id, **opts)
        return self._parquet("xray", document_id, **opts)

    @overload  # type: ignore[override]
    def get_extract(
        self, document_id: str, *, format: Literal["parquet"], **opts: Unpack[_RequestOptions]
    ) -> HttpResponse[bytes]: ...

    @overload
    def get_extract(
        self, document_id: str, *, format: Literal["json"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> HttpResponse[DocumentsGetExtractResponse]: ...

    def get_extract(
        self, document_id: str, *, format: Literal["json", "parquet"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> HttpResponse[DocumentsGetExtractResponse] | HttpResponse[bytes]:
        if format != "parquet":
            return super().get_extract(document_id, **opts)
        return self._parquet("extract", document_id, **opts)

    def _parquet(self, kind: str, document_id: str, **opts: Unpack[_RequestOptions]) -> HttpResponse[bytes]:
        response = self._client_wrapper.httpx_client.request(
            f"v1/ingest/document/{kind}/{encode_path_param(document_id)}",
            method="GET",
            params={"format": "parquet"},
            headers={"Accept": "application/octet-stream"},
            **opts,
        )
        return HttpResponse(response=response, data=_document_parquet(response))


class _DocumentsClient(DocumentsClient):
    _raw_client: _RawDocumentsClient

    def __init__(self, *, client_wrapper: SyncClientWrapper):
        self._raw_client = _RawDocumentsClient(client_wrapper=client_wrapper)

    @property
    def with_raw_response(self) -> _RawDocumentsClient:
        return self._raw_client

    @overload  # type: ignore[override]
    def get_xray(self, document_id: str, *, format: Literal["parquet"], **opts: Unpack[_RequestOptions]) -> bytes: ...

    @overload
    def get_xray(
        self, document_id: str, *, format: Literal["json"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> DocumentXray: ...

    def get_xray(
        self, document_id: str, *, format: Literal["json", "parquet"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> DocumentXray | bytes:
        response = self._raw_client.get_xray(document_id, format=format, **opts)
        return response.data

    @overload  # type: ignore[override]
    def get_extract(
        self, document_id: str, *, format: Literal["parquet"], **opts: Unpack[_RequestOptions]
    ) -> bytes: ...

    @overload
    def get_extract(
        self, document_id: str, *, format: Literal["json"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> DocumentsGetExtractResponse: ...

    def get_extract(
        self, document_id: str, *, format: Literal["json", "parquet"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> DocumentsGetExtractResponse | bytes:
        response = self._raw_client.get_extract(document_id, format=format, **opts)
        return response.data


class _AsyncRawDocumentsClient(AsyncRawDocumentsClient):
    @overload  # type: ignore[override]
    async def get_xray(
        self, document_id: str, *, format: Literal["parquet"], **opts: Unpack[_RequestOptions]
    ) -> AsyncHttpResponse[bytes]: ...

    @overload
    async def get_xray(
        self, document_id: str, *, format: Literal["json"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> AsyncHttpResponse[DocumentXray]: ...

    async def get_xray(
        self, document_id: str, *, format: Literal["json", "parquet"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> AsyncHttpResponse[DocumentXray] | AsyncHttpResponse[bytes]:
        if format != "parquet":
            return await super().get_xray(document_id, **opts)
        return await self._parquet("xray", document_id, **opts)

    @overload  # type: ignore[override]
    async def get_extract(
        self, document_id: str, *, format: Literal["parquet"], **opts: Unpack[_RequestOptions]
    ) -> AsyncHttpResponse[bytes]: ...

    @overload
    async def get_extract(
        self, document_id: str, *, format: Literal["json"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> AsyncHttpResponse[DocumentsGetExtractResponse]: ...

    async def get_extract(
        self, document_id: str, *, format: Literal["json", "parquet"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> AsyncHttpResponse[DocumentsGetExtractResponse] | AsyncHttpResponse[bytes]:
        if format != "parquet":
            return await super().get_extract(document_id, **opts)
        return await self._parquet("extract", document_id, **opts)

    async def _parquet(self, kind: str, document_id: str, **opts: Unpack[_RequestOptions]) -> AsyncHttpResponse[bytes]:
        response = await self._client_wrapper.httpx_client.request(
            f"v1/ingest/document/{kind}/{encode_path_param(document_id)}",
            method="GET",
            params={"format": "parquet"},
            headers={"Accept": "application/octet-stream"},
            **opts,
        )
        return AsyncHttpResponse(response=response, data=_document_parquet(response))


class _AsyncDocumentsClient(AsyncDocumentsClient):
    _raw_client: _AsyncRawDocumentsClient

    def __init__(self, *, client_wrapper: AsyncClientWrapper):
        self._raw_client = _AsyncRawDocumentsClient(client_wrapper=client_wrapper)

    @property
    def with_raw_response(self) -> _AsyncRawDocumentsClient:
        return self._raw_client

    @overload  # type: ignore[override]
    async def get_xray(
        self, document_id: str, *, format: Literal["parquet"], **opts: Unpack[_RequestOptions]
    ) -> bytes: ...

    @overload
    async def get_xray(
        self, document_id: str, *, format: Literal["json"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> DocumentXray: ...

    async def get_xray(
        self, document_id: str, *, format: Literal["json", "parquet"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> DocumentXray | bytes:
        response = await self._raw_client.get_xray(document_id, format=format, **opts)
        return response.data

    @overload  # type: ignore[override]
    async def get_extract(
        self, document_id: str, *, format: Literal["parquet"], **opts: Unpack[_RequestOptions]
    ) -> bytes: ...

    @overload
    async def get_extract(
        self, document_id: str, *, format: Literal["json"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> DocumentsGetExtractResponse: ...

    async def get_extract(
        self, document_id: str, *, format: Literal["json", "parquet"] | None = None, **opts: Unpack[_RequestOptions]
    ) -> DocumentsGetExtractResponse | bytes:
        response = await self._raw_client.get_extract(document_id, format=format, **opts)
        return response.data


class GroundX(GroundXBase):
    _documents: typing.Optional[_DocumentsClient]

    @property
    def documents(self) -> _DocumentsClient:
        if self._documents is None:
            self._documents = _DocumentsClient(client_wrapper=self._client_wrapper)
        return self._documents

    _workflows: typing.Optional[_WorkflowsClient]

    @property
    def workflows(self) -> _WorkflowsClient:
        if self._workflows is None:
            self._workflows = _WorkflowsClient(client_wrapper=self._client_wrapper)
        return self._workflows

    def load_extraction_definition(
        self,
        *,
        workflow_id: typing.Any = OMIT,
        path: typing.Any = OMIT,
        yaml_text: typing.Any = OMIT,
        mapping: typing.Any = OMIT,
        prepared: typing.Any = OMIT,
        mapping_kind: typing.Optional[str] = None,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> typing.Any:
        """
        Load an extraction definition from YAML/prepared input or an existing workflow ID.

        Extraction workflow helpers require the extract extra:
        `pip install groundx[extract]`.

        Parameters
        ----------
        workflow_id : typing.Any
            Existing GroundX workflow ID to load.
        path : typing.Any
            Path to an authored extraction YAML file. This is the common
            application path.
        yaml_text : typing.Any
            Authored extraction YAML as a string.
        mapping : typing.Any
            Authored extraction YAML as a mapping, or an existing workflow
            extract mapping when `mapping_kind="workflow_extract"` is set.
        prepared : typing.Any
            A `PreparedExtractionYaml` returned by `prepare_extraction_yaml`.
        mapping_kind : typing.Optional[str]
            Use `"workflow_extract"` only when `mapping` is an existing workflow
            extract payload. Existing workflow extracts are structurally
            validated and preserved without recompiling their authored source.
            Omit it for authored YAML-shaped mappings.
        request_options : typing.Optional[RequestOptions]
            Request-specific configuration forwarded to the generated workflow
            client. Valid only with `workflow_id`.

        Returns
        -------
        typing.Any
            An `ExtractionDefinition`.

        Examples
        --------
        >>> definition = client.load_extraction_definition(path="statement.yaml")
        >>> existing = client.load_extraction_definition(workflow_id="workflow-id")

        Notes
        -----
        When `workflow_id` is provided, it takes precedence over YAML/prepared
        inputs. Otherwise pass exactly one of `path`, `yaml_text`, `mapping`, or
        `prepared`.
        """
        selected = _select_extraction_definition_loader_source(
            workflow_id=workflow_id,
            path=path,
            yaml_text=yaml_text,
            mapping=mapping,
            prepared=prepared,
            mapping_kind=mapping_kind,
            request_options=request_options,
        )
        if selected == "workflow_id":
            return self.load_extraction_definition_from_workflow(
                typing.cast(str, workflow_id),
                request_options=request_options,
            )
        return self.load_extraction_definition_from_yaml(
            path=path,
            yaml_text=yaml_text,
            mapping=mapping,
            prepared=prepared,
            mapping_kind=mapping_kind,
        )

    def load_extraction_definition_from_yaml(
        self,
        *,
        path: typing.Any = OMIT,
        yaml_text: typing.Any = OMIT,
        mapping: typing.Any = OMIT,
        prepared: typing.Any = OMIT,
        mapping_kind: typing.Optional[str] = None,
    ) -> typing.Any:
        """
        Load an extraction definition from a YAML path, YAML text, mapping, or prepared object.

        Extraction workflow helpers require the extract extra:
        `pip install groundx[extract]`.

        Parameters
        ----------
        path : typing.Any
            Path to an authored extraction YAML file. This is the common
            application path.
        yaml_text : typing.Any
            Authored extraction YAML as a string.
        mapping : typing.Any
            Authored extraction YAML as a mapping, or an existing workflow
            extract mapping when `mapping_kind="workflow_extract"` is set.
        prepared : typing.Any
            A `PreparedExtractionYaml` returned by `prepare_extraction_yaml`.
        mapping_kind : typing.Optional[str]
            Use `"workflow_extract"` only when `mapping` is an existing workflow
            extract payload. Omit it for authored YAML-shaped mappings.

        Returns
        -------
        typing.Any
            An `ExtractionDefinition` containing the persisted workflow extract
            and workflow-level settings such as template, custom steps, output
            routes, and leaf fields.

        Examples
        --------
        >>> definition = client.load_extraction_definition_from_yaml(path="statement.yaml")

        Prefer `load_extraction_definition(...)` for new code when the source
        may be either YAML or an existing workflow ID.
        Authored YAML may be pure legacy or explicitly marked v1 YAML. Existing
        workflow extract mappings must use `mapping_kind="workflow_extract"`;
        Existing workflow extracts return `prepared=None`; only authored YAML
        sources are compiled into a prepared definition. Mixed payloads that
        leak authoring-only workflow metadata into execution extracts are
        rejected.
        Loading authored YAML sources runs the deprecated local compiler and
        emits a `DeprecationWarning`; it will be removed in the next breaking
        SDK release. Submit authored YAML unchanged with
        `create_extraction_workflow`/`update_extraction_workflow` and read
        workflows back with `load_extraction_definition_from_workflow`.
        """
        extraction_workflows = _import_extraction_workflows()
        return extraction_workflows.load_extraction_definition_from_yaml(
            path=path,
            yaml_text=yaml_text,
            mapping=mapping,
            prepared=prepared,
            mapping_kind=mapping_kind,
        )

    def load_extraction_definition_from_workflow(
        self,
        workflow_id: str,
        *,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> typing.Any:
        """
        Load an extraction definition from an existing workflow ID.

        Extraction workflow helpers require the extract extra:
        `pip install groundx[extract]`.

        Parameters
        ----------
        workflow_id : str
            Existing GroundX workflow ID.
        request_options : typing.Optional[RequestOptions]
            Request-specific configuration forwarded to the generated workflow
            client.

        Returns
        -------
        typing.Any
            An `ExtractionDefinition` loaded from the workflow response.
            Existing workflow extracts are preserved and return a definition
            with `prepared=None`.

        Examples
        --------
        >>> definition = client.load_extraction_definition_from_workflow("workflow-id")

        Prefer `load_extraction_definition(workflow_id=...)` for new code when
        the source may be either YAML or an existing workflow ID.

        Notes
        -----
        Existing workflow extracts return `prepared=None`; the create/update
        payload remains reusable, but the persisted authored snapshot is not
        recompiled or treated as current authoring input.
        """
        extraction_workflows = _import_extraction_workflows()
        response = self.workflows.get(workflow_id, request_options=request_options)
        return extraction_workflows.load_extraction_definition_from_workflow_response(
            workflow_id,
            response,
        )

    def create_extraction_workflow(
        self,
        *,
        path: typing.Any = OMIT,
        yaml_text: typing.Any = OMIT,
        name: typing.Optional[str] = None,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> typing.Any:
        """
        Create an extraction workflow from authored YAML.

        Parameters
        ----------
        path : typing.Any
            Path to an authored extraction YAML file.
        yaml_text : typing.Any
            Authored extraction YAML as a string.
        name : typing.Optional[str]
            Workflow name. Required for create.
        request_options : typing.Optional[RequestOptions]
            Request-specific configuration forwarded to the generated workflow
            client.

        Returns
        -------
        typing.Any
            The generated workflow create response.

        Examples
        --------
        >>> workflow = client.create_extraction_workflow(
        ...     path="statement.yaml",
        ...     name="statement extraction",
        ... )
        >>> client.workflows.add_to_id(id=bucket_id, workflow_id=workflow.workflow.workflow_id)

        Notes
        -----
        Pass exactly one of `path` or `yaml_text`. The SDK sends that authored
        YAML unchanged to the workflow API. Cashbot owns validation and
        compilation.
        Assign the returned workflow to a bucket, group, or account explicitly.
        """
        if not isinstance(name, str) or not name:
            raise ValueError("workflow name is required")
        yaml_source = _read_authored_extraction_yaml(path=path, yaml_text=yaml_text)
        return self.workflows.create(
            name=name,
            yaml=yaml_source,
            request_options=request_options,
        )

    def update_extraction_workflow(
        self,
        workflow_id: str,
        *,
        path: typing.Any = OMIT,
        yaml_text: typing.Any = OMIT,
        name: typing.Any = OMIT,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> typing.Any:
        """
        Update an extraction workflow from authored YAML.

        Parameters
        ----------
        workflow_id : str
            Existing workflow ID to update.
        path : typing.Any
            Path to an authored extraction YAML file.
        yaml_text : typing.Any
            Authored extraction YAML as a string.
        name : typing.Any
            Optional workflow name.
        request_options : typing.Optional[RequestOptions]
            Request-specific configuration forwarded to the generated workflow
            client.

        Returns
        -------
        typing.Any
            The generated workflow update response.

        Examples
        --------
        >>> client.update_extraction_workflow(
        ...     "workflow-id",
        ...     path="statement.yaml",
        ...     name="statement extraction",
        ... )

        Notes
        -----
        Pass exactly one of `path` or `yaml_text`. The SDK sends that authored
        YAML unchanged to the workflow API. Cashbot owns validation and
        compilation.
        """
        kwargs: typing.Dict[str, typing.Any] = {
            "yaml": _read_authored_extraction_yaml(path=path, yaml_text=yaml_text),
            "request_options": request_options,
        }
        if name is not OMIT:
            kwargs["name"] = name
        return self.workflows.update(workflow_id, **kwargs)

    def ingest(
        self,
        *,
        documents: typing.Sequence[Document],
        batch_size: int = 10,
        wait_for_complete: bool = False,
        upload_api: typing.Optional[str] = None,
        callback_url: typing.Optional[str] = None,
        callback_data: typing.Optional[str] = None,
        override_batch_size: typing.Optional[bool] = False,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> IngestResponse:
        """
        Ingest local or hosted documents into a GroundX bucket.

        Parameters
        ----------
        documents : typing.Sequence[Document]

        # defines how many files to send per batch
        # ignored unless wait_for_complete is True
        batch_size : typing.Optional[int]

        # will turn on progress bar and wait for ingestion to complete
        wait_for_complete : typing.Optional[bool]

        # optional legacy endpoint; default uses the configured GroundX API
        # legacy endpoints accept 'name' and 'type' and return a JSON 'URL'
        upload_api : typing.Optional[str]

        # an endpoint that will receive processing event updates as POST
        callback_url : typing.Optional[str]

        # a string that is returned, along with processing event updates,
        # to the callback URL.
        callback_data : typing.Optional[str]

        request_options : typing.Optional[RequestOptions]
            Request-specific configuration.

        Returns
        -------
        IngestResponse
            Documents successfully uploaded

        Examples
        --------
        from groundx import Document, GroundX

        client = GroundX(
            api_key="YOUR_API_KEY",
        )

        client.ingest(
            documents=[
                Document(
                    bucket_id=1234,
                    file_name="my_file1.txt",
                    file_path="https://my.source.url.com/file1.txt",
                    file_type="txt",
                )
            ],
        )
        """
        remote_documents, local_documents = prep_documents(documents)

        if len(remote_documents) + len(local_documents) == 0:
            raise ValueError("No valid documents were provided")

        max_n = MAX_BATCH_SIZE
        if override_batch_size:
            max_n = 1000

        if wait_for_complete:
            with tqdm(
                total=len(remote_documents) + len(local_documents),
                desc="Ingesting Files",
                unit="file",
            ) as pbar:
                n = max(MIN_BATCH_SIZE, min(batch_size or MIN_BATCH_SIZE, max_n))

                remote_batch: typing.List[IngestRemoteDocument] = []
                ingest = IngestResponse(ingest=IngestStatus(process_id="", status="queued"))

                progress = float(len(remote_documents))
                for rd in remote_documents:
                    if len(remote_batch) >= n:
                        ingest = self.documents.ingest_remote(
                            documents=remote_batch,
                            callback_url=callback_url,
                            callback_data=callback_data,
                            request_options=request_options,
                        )
                        ingest, progress = self._monitor_batch(ingest, progress, pbar)

                        remote_batch = []

                    remote_batch.append(rd)
                    pbar.update(0.25)
                    progress -= 0.25

                if remote_batch:
                    ingest = self.documents.ingest_remote(
                        documents=remote_batch,
                        callback_data=callback_data,
                        callback_url=callback_url,
                        request_options=request_options,
                    )
                    ingest, progress = self._monitor_batch(ingest, progress, pbar)

                if progress > 0:
                    pbar.update(progress)

                current_batch_size = 0
                local_batch: typing.List[Document] = []

                progress = float(len(local_documents))
                for ld in local_documents:
                    fp = Path(os.path.expanduser(ld.file_path))
                    file_size = fp.stat().st_size

                    if (current_batch_size + file_size > MAX_BATCH_SIZE_BYTES) or (len(local_batch) >= n):
                        up_docs, progress = self._process_local(
                            local_batch, upload_api, progress, pbar, request_options
                        )

                        ingest = self.documents.ingest_remote(
                            documents=up_docs,
                            callback_url=callback_url,
                            callback_data=callback_data,
                            request_options=request_options,
                        )
                        ingest, progress = self._monitor_batch(ingest, progress, pbar)

                        local_batch = []
                        current_batch_size = 0

                    local_batch.append(ld)
                    current_batch_size += file_size

                if local_batch:
                    up_docs, progress = self._process_local(local_batch, upload_api, progress, pbar, request_options)

                    ingest = self.documents.ingest_remote(
                        documents=up_docs,
                        callback_data=callback_data,
                        callback_url=callback_url,
                        request_options=request_options,
                    )
                    ingest, progress = self._monitor_batch(ingest, progress, pbar)

                if progress > 0:
                    pbar.update(progress)

                return ingest
        elif len(remote_documents) + len(local_documents) > max_n:
            raise ValueError("You have sent too many documents in this request")

        up_docs, _ = self._process_local(local_documents, upload_api, 0, None, request_options)
        remote_documents.extend(up_docs)

        return self.documents.ingest_remote(
            documents=remote_documents,
            callback_url=callback_url,
            callback_data=callback_data,
            request_options=request_options,
        )

    def ingest_directory(
        self,
        *,
        bucket_id: int,
        path: str,
        file_access: typing.Optional[FileAccessPolicy] = None,
        batch_size: int = 10,
        upload_api: typing.Optional[str] = None,
        callback_url: typing.Optional[str] = None,
        callback_data: typing.Optional[str] = None,
        override_batch_size: typing.Optional[bool] = False,
        request_options: typing.Optional[RequestOptions] = None,
    ):
        """
        Ingest documents from a local directory into a GroundX bucket.

        Parameters
        ----------
        bucket_id : int
        path : str
        batch_size : type.Optional[int]

        # optional legacy endpoint; default uses the configured GroundX API
        # legacy endpoints accept 'name' and 'type' and return a JSON 'URL'
        upload_api : typing.Optional[str]

        # an endpoint that will receive processing event updates as POST
        callback_url : typing.Optional[str]

        # a string that is returned, along with processing event updates,
        # to the callback URL.
        callback_data : typing.Optional[str]

        request_options : typing.Optional[RequestOptions]
            Request-specific configuration.

        Returns
        -------
        IngestResponse
            Documents successfully uploaded

        Examples
        --------
        from groundx import Document, GroundX

        client = GroundX(
            api_key="YOUR_API_KEY",
        )

        client.ingest_directory(
            bucket_id=0,
            path="/path/to/directory"
        )
        """

        def is_valid_local_directory(path: str) -> bool:
            expanded_path = os.path.expanduser(path)
            return os.path.isdir(expanded_path)

        def load_directory_files(directory: str) -> typing.List[Path]:
            dir_path = Path(directory)

            matched_files: typing.List[Path] = []
            for file in dir_path.rglob("*"):
                for sd in split_doc(file):
                    matched_files.append(sd)

            return matched_files

        if bucket_id < 1:
            raise ValueError(f"Invalid bucket_id: {bucket_id}")

        if is_valid_local_directory(path) is not True:
            raise ValueError(f"Invalid directory path: {path}")

        files = load_directory_files(path)

        if len(files) < 1:
            raise ValueError(f"No supported files found in directory: {path}")

        current_batch: typing.List[Path] = []
        current_batch_size: int = 0

        max_n = MAX_BATCH_SIZE
        if override_batch_size:
            max_n = 1000

        n = max(MIN_BATCH_SIZE, min(batch_size or MIN_BATCH_SIZE, max_n))

        with tqdm(total=len(files), desc="Ingesting Files", unit="file") as pbar:
            for file in files:
                file_size = file.stat().st_size

                if (current_batch_size + file_size > MAX_BATCH_SIZE_BYTES) or (len(current_batch) >= n):
                    self._upload_file_batch(
                        bucket_id,
                        current_batch,
                        upload_api,
                        callback_url,
                        callback_data,
                        request_options,
                        pbar,
                        file_access,
                    )
                    current_batch = []
                    current_batch_size = 0

                current_batch.append(file)
                current_batch_size += file_size

            if current_batch:
                self._upload_file_batch(
                    bucket_id,
                    current_batch,
                    upload_api,
                    callback_url,
                    callback_data,
                    request_options,
                    pbar,
                    file_access,
                )

    def _upload_file(
        self,
        endpoint: typing.Optional[str],
        file_path: Path,
        *,
        bucket_id: typing.Optional[int] = None,
        file_access: typing.Optional[FileAccessPolicy] = None,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> str:
        file_name = os.path.basename(file_path)
        file_extension = os.path.splitext(file_name)[1][1:].lower()
        if f".{file_extension}" in SUFFIX_ALIASES:
            file_extension = SUFFIX_ALIASES[f".{file_extension}"]

        expires_at = None
        if endpoint is None:
            if bucket_id is None:
                raise ValueError("A bucket ID is required to upload through GroundX")
            grant = self.buckets.file_upload(
                bucket_id,
                file_name=file_name,
                file_type=file_extension,
                file_access=file_access,
                request_options=_upload_request_options(request_options),
            )
            presigned_info = _upload_info(grant)
            expires_at = grant.expires_at.timestamp()
        else:
            if bucket_id is not None:
                _check_legacy_upload(self.buckets.get(bucket_id, request_options=request_options), file_access)
            presigned_info = get_presigned_url(endpoint, file_name, file_extension)

        upload_url = presigned_info["URL"]
        headers, hosted_url = _upload_headers_from_presign(presigned_info.get("Header", {}))
        method = presigned_info.get("Method", "PUT").upper()

        try:
            with open(file_path, "rb") as f:
                file_data = f.read()
        except Exception as e:
            raise ValueError(f"Error reading file {file_path}: {e}")

        if method == "PUT":
            upload_response = _put_upload_file(upload_url, file_data, headers, expires_at)
        else:
            raise ValueError(f"Unsupported HTTP method: {method}")

        if upload_response.status_code not in (200, 201):
            raise Exception(f"Upload failed: {upload_response.status_code} - {upload_response.text}")

        response_hosted_url = _header_value(upload_response.headers, HOSTED_URL_HEADER)
        if response_hosted_url is not None:
            return response_hosted_url

        if hosted_url is not None:
            return hosted_url

        return strip_query_params(upload_url)

    def _process_local(
        self,
        local_docs: typing.List[Document],
        upload_api: typing.Optional[str],
        progress: float,
        pbar: typing.Optional[typing.Any] = None,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> typing.Tuple[typing.List[IngestRemoteDocument], float]:
        remote_docs: typing.List[IngestRemoteDocument] = []
        for d in local_docs:
            splits = split_doc(Path(os.path.expanduser(d.file_path)))

            for sd in splits:
                url = self._upload_file(
                    upload_api,
                    sd,
                    bucket_id=d.bucket_id,
                    file_access=d.file_access,
                    request_options=request_options,
                )

                ft = d.file_type
                if sd.suffix.lower() in SUFFIX_ALIASES:
                    ft = SUFFIX_ALIASES[sd.suffix.lower()]

                fn = sd.name
                if len(splits) == 1 and d.file_name:
                    fn = d.file_name

                remote_docs.append(
                    IngestRemoteDocument(
                        bucket_id=d.bucket_id,
                        file_access=d.file_access,
                        file_name=fn,
                        file_type=ft,
                        filter=d.filter,
                        process_level=d.process_level,
                        search_data=d.search_data,
                        source_url=url,
                    )
                )

                progress -= 0.25
                if pbar is not None and pbar.update is not None:
                    pbar.update(0.25)

        return remote_docs, progress

    def _monitor_batch(
        self,
        ingest: IngestResponse,
        progress: float,
        pbar: typing.Any,
    ) -> typing.Tuple[IngestResponse, float]:
        completed_files: typing.Set[str] = set()

        while ingest.ingest.status not in ["complete", "error", "cancelled"]:
            time.sleep(3)
            ingest = self.documents.get_processing_status_by_id(ingest.ingest.process_id)

            if ingest.ingest.progress:
                if ingest.ingest.progress.processing and ingest.ingest.progress.processing.documents:
                    for doc in ingest.ingest.progress.processing.documents:
                        if doc.status in ["complete", "error", "cancelled"] and doc.document_id not in completed_files:
                            pbar.update(0.75)
                            progress -= 0.75
                            completed_files.add(doc.document_id)
                if ingest.ingest.progress.complete and ingest.ingest.progress.complete.documents:
                    for doc in ingest.ingest.progress.complete.documents:
                        if doc.status in ["complete", "error", "cancelled"] and doc.document_id not in completed_files:
                            pbar.update(0.75)
                            progress -= 0.75
                            completed_files.add(doc.document_id)
                if ingest.ingest.progress.cancelled and ingest.ingest.progress.cancelled.documents:
                    for doc in ingest.ingest.progress.cancelled.documents:
                        if doc.status in ["complete", "error", "cancelled"] and doc.document_id not in completed_files:
                            pbar.update(0.75)
                            progress -= 0.75
                            completed_files.add(doc.document_id)
                if ingest.ingest.progress.errors and ingest.ingest.progress.errors.documents:
                    for doc in ingest.ingest.progress.errors.documents:
                        if doc.status in ["complete", "error", "cancelled"] and doc.document_id not in completed_files:
                            pbar.update(0.75)
                            progress -= 0.75
                            completed_files.add(doc.document_id)

        if ingest.ingest.status in ["error", "cancelled"]:
            raise ValueError(f"Ingest failed with status: {ingest.ingest.status}")

        return ingest, progress

    def _upload_file_batch(
        self,
        bucket_id: int,
        batch: typing.List[Path],
        upload_api: typing.Optional[str],
        callback_url: typing.Optional[str],
        callback_data: typing.Optional[str],
        request_options: typing.Optional[RequestOptions],
        pbar: typing.Any,
        file_access: typing.Optional[FileAccessPolicy] = None,
    ) -> None:
        docs: typing.List[Document] = []

        progress = float(len(batch))
        for file in batch:
            url = self._upload_file(
                upload_api,
                file,
                bucket_id=bucket_id,
                file_access=file_access,
                request_options=request_options,
            )
            if file.suffix.lower() in SUFFIX_ALIASES:
                docs.append(
                    Document(
                        bucket_id=bucket_id,
                        file_access=file_access,
                        file_name=file.name,
                        file_path=url,
                        file_type=SUFFIX_ALIASES[file.suffix.lower()],
                    ),
                )
            else:
                docs.append(
                    Document(
                        bucket_id=bucket_id,
                        file_access=file_access,
                        file_name=file.name,
                        file_path=url,
                    ),
                )
            pbar.update(0.25)
            progress -= 0.25

        if docs:
            ingest = self.ingest(
                documents=docs,
                callback_data=callback_data,
                callback_url=callback_url,
                request_options=request_options,
            )
            ingest, progress = self._monitor_batch(ingest, progress, pbar)

        if progress > 0:
            pbar.update(progress)


class AsyncGroundX(AsyncGroundXBase):
    _documents: typing.Optional[_AsyncDocumentsClient]

    @property
    def documents(self) -> _AsyncDocumentsClient:
        if self._documents is None:
            self._documents = _AsyncDocumentsClient(client_wrapper=self._client_wrapper)
        return self._documents

    _workflows: typing.Optional[_AsyncWorkflowsClient]

    @property
    def workflows(self) -> _AsyncWorkflowsClient:
        if self._workflows is None:
            self._workflows = _AsyncWorkflowsClient(client_wrapper=self._client_wrapper)
        return self._workflows

    async def load_extraction_definition(
        self,
        *,
        workflow_id: typing.Any = OMIT,
        path: typing.Any = OMIT,
        yaml_text: typing.Any = OMIT,
        mapping: typing.Any = OMIT,
        prepared: typing.Any = OMIT,
        mapping_kind: typing.Optional[str] = None,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> typing.Any:
        """
        Load an extraction definition from YAML/prepared input or an existing workflow ID.

        Parameters
        ----------
        workflow_id : typing.Any
            Existing GroundX workflow ID to load.
        path : typing.Any
            Path to an authored extraction YAML file.
        yaml_text : typing.Any
            Authored extraction YAML as a string.
        mapping : typing.Any
            Authored extraction YAML as a mapping, or an existing workflow
            extract mapping when `mapping_kind="workflow_extract"` is set.
        prepared : typing.Any
            A `PreparedExtractionYaml` returned by `prepare_extraction_yaml`.
        mapping_kind : typing.Optional[str]
            Use `"workflow_extract"` only when `mapping` is an existing workflow
            extract payload.
        request_options : typing.Optional[RequestOptions]
            Request-specific configuration forwarded to the generated workflow
            client. Valid only with `workflow_id`.

        Returns
        -------
        typing.Any
            An `ExtractionDefinition`.

        Examples
        --------
        >>> definition = await client.load_extraction_definition(path="statement.yaml")
        >>> existing = await client.load_extraction_definition(workflow_id="workflow-id")

        Notes
        -----
        When `workflow_id` is provided, it takes precedence over YAML/prepared
        inputs. Otherwise pass exactly one of `path`, `yaml_text`, `mapping`, or
        `prepared`.
        """
        selected = _select_extraction_definition_loader_source(
            workflow_id=workflow_id,
            path=path,
            yaml_text=yaml_text,
            mapping=mapping,
            prepared=prepared,
            mapping_kind=mapping_kind,
            request_options=request_options,
        )
        if selected == "workflow_id":
            return await self.load_extraction_definition_from_workflow(
                typing.cast(str, workflow_id),
                request_options=request_options,
            )
        return await self.load_extraction_definition_from_yaml(
            path=path,
            yaml_text=yaml_text,
            mapping=mapping,
            prepared=prepared,
            mapping_kind=mapping_kind,
        )

    async def load_extraction_definition_from_yaml(
        self,
        *,
        path: typing.Any = OMIT,
        yaml_text: typing.Any = OMIT,
        mapping: typing.Any = OMIT,
        prepared: typing.Any = OMIT,
        mapping_kind: typing.Optional[str] = None,
    ) -> typing.Any:
        """
        Load an extraction definition from a YAML path, YAML text, mapping, or prepared object.

        Parameters
        ----------
        path : typing.Any
            Path to an authored extraction YAML file.
        yaml_text : typing.Any
            Authored extraction YAML as a string.
        mapping : typing.Any
            Authored extraction YAML as a mapping, or an existing workflow
            extract mapping when `mapping_kind="workflow_extract"` is set.
        prepared : typing.Any
            A `PreparedExtractionYaml` returned by `prepare_extraction_yaml`.
        mapping_kind : typing.Optional[str]
            Use `"workflow_extract"` only when `mapping` is an existing workflow
            extract payload.

        Returns
        -------
        typing.Any
            An `ExtractionDefinition`.

        Examples
        --------
        >>> definition = await client.load_extraction_definition_from_yaml(path="statement.yaml")

        Prefer `load_extraction_definition(...)` for new code when the source
        may be either YAML or an existing workflow ID.
        Authored YAML may be pure legacy or explicitly marked v1 YAML. Existing
        workflow extract mappings must use `mapping_kind="workflow_extract"`;
        Existing workflow extracts return `prepared=None`; only authored YAML
        sources are compiled into a prepared definition. Mixed payloads that
        leak authoring-only workflow metadata into execution extracts are
        rejected.
        Loading authored YAML sources runs the deprecated local compiler and
        emits a `DeprecationWarning`; it will be removed in the next breaking
        SDK release. Submit authored YAML unchanged with
        `create_extraction_workflow`/`update_extraction_workflow` and read
        workflows back with `load_extraction_definition_from_workflow`.
        """
        extraction_workflows = _import_extraction_workflows()
        return extraction_workflows.load_extraction_definition_from_yaml(
            path=path,
            yaml_text=yaml_text,
            mapping=mapping,
            prepared=prepared,
            mapping_kind=mapping_kind,
        )

    async def load_extraction_definition_from_workflow(
        self,
        workflow_id: str,
        *,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> typing.Any:
        """
        Load an extraction definition from an existing workflow ID.

        Parameters
        ----------
        workflow_id : str
            Existing GroundX workflow ID.
        request_options : typing.Optional[RequestOptions]
            Request-specific configuration forwarded to the generated workflow
            client.

        Returns
        -------
        typing.Any
            An `ExtractionDefinition` that preserves the existing workflow
            extract and has `prepared=None`.

        Examples
        --------
        >>> definition = await client.load_extraction_definition_from_workflow("workflow-id")

        Prefer `load_extraction_definition(workflow_id=...)` for new code when
        the source may be either YAML or an existing workflow ID.

        Existing workflow extracts are not recompiled as authored YAML.
        """
        extraction_workflows = _import_extraction_workflows()
        response = await self.workflows.get(
            workflow_id,
            request_options=request_options,
        )
        return extraction_workflows.load_extraction_definition_from_workflow_response(
            workflow_id,
            response,
        )

    async def create_extraction_workflow(
        self,
        *,
        path: typing.Any = OMIT,
        yaml_text: typing.Any = OMIT,
        name: typing.Optional[str] = None,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> typing.Any:
        """
        Create an extraction workflow from authored YAML.

        Parameters
        ----------
        path : typing.Any
            Path to an authored extraction YAML file.
        yaml_text : typing.Any
            Authored extraction YAML as a string.
        name : typing.Optional[str]
            Workflow name. Required for create.
        request_options : typing.Optional[RequestOptions]
            Request-specific configuration forwarded to the generated workflow
            client.

        Returns
        -------
        typing.Any
            The generated workflow create response.

        Examples
        --------
        >>> workflow = await client.create_extraction_workflow(
        ...     path="statement.yaml",
        ...     name="statement extraction",
        ... )

        Pass exactly one of `path` or `yaml_text`. Cashbot validates and
        compiles the unchanged YAML.
        """
        if not isinstance(name, str) or not name:
            raise ValueError("workflow name is required")
        yaml_source = _read_authored_extraction_yaml(path=path, yaml_text=yaml_text)
        return await self.workflows.create(
            name=name,
            yaml=yaml_source,
            request_options=request_options,
        )

    async def update_extraction_workflow(
        self,
        workflow_id: str,
        *,
        path: typing.Any = OMIT,
        yaml_text: typing.Any = OMIT,
        name: typing.Any = OMIT,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> typing.Any:
        """
        Update an extraction workflow from authored YAML.

        Parameters
        ----------
        workflow_id : str
            Existing workflow ID to update.
        path : typing.Any
            Path to an authored extraction YAML file.
        yaml_text : typing.Any
            Authored extraction YAML as a string.
        name : typing.Any
            Optional workflow name.
        request_options : typing.Optional[RequestOptions]
            Request-specific configuration forwarded to the generated workflow
            client.

        Returns
        -------
        typing.Any
            The generated workflow update response.

        Examples
        --------
        >>> await client.update_extraction_workflow(
        ...     "workflow-id",
        ...     path="statement.yaml",
        ...     name="statement extraction",
        ... )

        Notes
        -----
        Pass exactly one of `path` or `yaml_text`. Cashbot validates and
        compiles the unchanged YAML.
        """
        kwargs: typing.Dict[str, typing.Any] = {
            "yaml": _read_authored_extraction_yaml(path=path, yaml_text=yaml_text),
            "request_options": request_options,
        }
        if name is not OMIT:
            kwargs["name"] = name
        return await self.workflows.update(workflow_id, **kwargs)

    async def ingest(
        self,
        *,
        documents: typing.Sequence[Document],
        upload_api: typing.Optional[str] = None,
        callback_url: typing.Optional[str] = None,
        callback_data: typing.Optional[str] = None,
        override_batch_size: typing.Optional[bool] = False,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> IngestResponse:
        """
        Ingest local or hosted documents into a GroundX bucket.

        Parameters
        ----------
        documents : typing.Sequence[Document]

        # optional legacy endpoint; default uses the configured GroundX API
        # legacy endpoints accept 'name' and 'type' and return a JSON 'URL'
        upload_api : typing.Optional[str]

        # an endpoint that will receive processing event updates as POST
        callback_url : typing.Optional[str]

        # a string that is returned, along with processing event updates,
        # to the callback URL.
        callback_data : typing.Optional[str]

        request_options : typing.Optional[RequestOptions]
            Request-specific configuration.

        Returns
        -------
        IngestResponse
            Documents successfully uploaded

        Examples
        --------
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
                        file_path="https://my.source.url.com/file1.txt",
                        file_type="txt",
                    )
                ],
            )

        asyncio.run(main())
        """
        remote_documents, local_documents = prep_documents(documents)

        max_n = MAX_BATCH_SIZE
        if override_batch_size:
            max_n = 1000

        if len(remote_documents) + len(local_documents) > max_n:
            raise ValueError("You have sent too many documents in this request")

        if len(remote_documents) + len(local_documents) == 0:
            raise ValueError("No valid documents were provided")

        for d in local_documents:
            splits = split_doc(Path(os.path.expanduser(d.file_path)))

            for sd in splits:
                url = await self._upload_file(
                    upload_api,
                    sd,
                    bucket_id=d.bucket_id,
                    file_access=d.file_access,
                    request_options=request_options,
                )

                ft = d.file_type
                if sd.suffix.lower() in SUFFIX_ALIASES:
                    ft = SUFFIX_ALIASES[sd.suffix.lower()]

                fn = sd.name
                if len(splits) == 1 and d.file_name:
                    fn = d.file_name

                remote_documents.append(
                    IngestRemoteDocument(
                        bucket_id=d.bucket_id,
                        file_access=d.file_access,
                        file_name=fn,
                        file_type=ft,
                        filter=d.filter,
                        process_level=d.process_level,
                        search_data=d.search_data,
                        source_url=url,
                    )
                )

        return await self.documents.ingest_remote(
            documents=remote_documents,
            callback_url=callback_url,
            callback_data=callback_data,
            request_options=request_options,
        )

    async def _upload_file(
        self,
        endpoint: typing.Optional[str],
        file_path: Path,
        *,
        bucket_id: typing.Optional[int] = None,
        file_access: typing.Optional[FileAccessPolicy] = None,
        request_options: typing.Optional[RequestOptions] = None,
    ) -> str:
        file_name = os.path.basename(file_path)
        file_extension = os.path.splitext(file_name)[1][1:].lower()
        if f".{file_extension}" in SUFFIX_ALIASES:
            file_extension = SUFFIX_ALIASES[f".{file_extension}"]

        expires_at = None
        if endpoint is None:
            if bucket_id is None:
                raise ValueError("A bucket ID is required to upload through GroundX")
            grant = await self.buckets.file_upload(
                bucket_id,
                file_name=file_name,
                file_type=file_extension,
                file_access=file_access,
                request_options=_upload_request_options(request_options),
            )
            presigned_info = _upload_info(grant)
            expires_at = grant.expires_at.timestamp()
        else:
            if bucket_id is not None:
                _check_legacy_upload(await self.buckets.get(bucket_id, request_options=request_options), file_access)
            presigned_info = get_presigned_url(endpoint, file_name, file_extension)

        upload_url = presigned_info["URL"]
        headers, hosted_url = _upload_headers_from_presign(presigned_info.get("Header", {}))
        method = presigned_info.get("Method", "PUT").upper()

        try:
            with open(file_path, "rb") as f:
                file_data = f.read()
        except Exception as e:
            raise ValueError(f"Error reading file {file_path}: {e}")

        if method == "PUT":
            upload_response = _put_upload_file(upload_url, file_data, headers, expires_at)
        else:
            raise ValueError(f"Unsupported HTTP method: {method}")

        if upload_response.status_code not in (200, 201):
            raise Exception(f"Upload failed: {upload_response.status_code} - {upload_response.text}")

        response_hosted_url = _header_value(upload_response.headers, HOSTED_URL_HEADER)
        if response_hosted_url is not None:
            return response_hosted_url

        if hosted_url is not None:
            return hosted_url

        return strip_query_params(upload_url)
