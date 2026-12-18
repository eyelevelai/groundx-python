import json
import typing
from pathlib import Path

import requests
from ..services.http import bounded_file_get, redacted_file_url
from ..services.upload import (
    OBJECT_STORE_CONNECT_TIMEOUT_SECONDS,
    OBJECT_STORE_READ_TIMEOUT_SECONDS,
    OBJECT_STORE_TOTAL_TIMEOUT_SECONDS,
    Upload,
)
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from pydantic_core import InitErrorDetails
from typing_extensions import Annotated

if typing.TYPE_CHECKING:
    from .document import DocumentRequest


class GroundXDocument(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    base_url: str
    document_id: str = Field(alias="documentID")
    task_id: str = Field(alias="taskID")

    def xray_path(self) -> str:
        return f"layout/processed/{self.task_id}/{self.document_id}-xray.json"

    def xray_url(self, base: typing.Optional[str] = None) -> str:
        if not base:
            base = self.base_url
        if base.endswith("/"):
            base = base[:-1]
        return f"{base}/layout/processed/{self.task_id}/{self.document_id}-xray.json"

    def xray(
        self,
        cache_dir: Path,
        upload: typing.Optional[Upload] = None,
        clear_cache: bool = False,
        is_test: bool = False,
        base: typing.Optional[str] = None,
        *,
        xray_url: typing.Optional[str] = None,
        api_key: typing.Optional[str] = None,
        customer_key: typing.Optional[str] = None,
        trusted_file_roots: typing.Sequence[str] = (),
    ) -> "XRayDocument":
        return XRayDocument.download(
            self,
            cache_dir=cache_dir,
            upload=upload,
            clear_cache=clear_cache,
            is_test=is_test,
            base=base,
            xray_url=xray_url,
            api_key=api_key,
            customer_key=customer_key,
            trusted_file_roots=trusted_file_roots,
        )


class GroundXResponse(BaseModel):
    code: int
    document_id: str = Field(alias="documentID")
    model_id: int = Field(alias="modelID")
    processor_id: int = Field(alias="processorID")
    result_url: str = Field(alias="resultURL")
    task_id: str = Field(alias="taskID")


class BoundingBox(BaseModel):
    bottomRightX: float
    bottomRightY: float
    topLeftX: float
    topLeftY: float
    corrected: typing.Optional[bool]
    pageNumber: typing.Optional[int]


json_fields: typing.List[str] = [
    "chunkKeywords",
    "fileKeywords",
    "fileSummary",
    "sectionKeywords",
    "sectionSummary",
    "suggestedText",
]


class Chunk(BaseModel):
    boundingBoxes: Annotated[typing.List[BoundingBox], Field(default_factory=list)]
    chunk: typing.Optional[str] = None
    chunkKeywords: typing.Optional[str] = None
    contentType: Annotated[typing.List[str], Field(default_factory=list)]
    customChunkOutputs: typing.Optional[typing.Dict[str, typing.Any]] = None
    customDocumentOutputs: typing.Optional[typing.Dict[str, typing.Any]] = None
    customSectionOutputs: typing.Optional[typing.Dict[str, typing.Any]] = None
    fileKeywords: typing.Optional[str] = None
    fileSummary: typing.Optional[str] = None
    json_: typing.Optional[typing.List[typing.Any]] = Field(default=None, alias="json")
    multimodalUrl: typing.Optional[str] = None
    narrative: typing.Optional[typing.List[str]] = None
    pageNumbers: Annotated[typing.List[int], Field(default_factory=list)]
    sectionKeywords: typing.Optional[str] = None
    sectionSummary: typing.Optional[str] = None
    suggestedText: typing.Optional[str] = None
    text: typing.Optional[str] = None

    @field_validator("boundingBoxes", mode="before")
    @classmethod
    def chunks_none(cls, v: typing.Optional[typing.List[BoundingBox]]):
        return [] if v is None else v

    @field_validator("contentType", mode="before")
    @classmethod
    def content_type_none(cls, v: typing.Optional[typing.List[str]]):
        return [] if v is None else v

    @field_validator("pageNumbers", mode="before")
    @classmethod
    def page_numbers_none(cls, v: typing.Optional[typing.List[int]]):
        return [] if v is None else v

    def get_extract(self) -> typing.Dict[str, typing.Any]:
        chunk_dict = self.model_dump(exclude_none=True)

        if "boundingBoxes" in chunk_dict:
            chunk_dict.pop("boundingBoxes")
        if "json_" in chunk_dict:
            chunk_dict.pop("json_")
        if "narrative" in chunk_dict:
            chunk_dict.pop("narrative")
        if "text" in chunk_dict:
            chunk_dict.pop("text")

        for k, v in chunk_dict.items():
            if k in json_fields:
                try:
                    chunk_dict[k] = json.loads(v)
                except:
                    continue

        return chunk_dict


class DocumentPage(BaseModel):
    chunks: Annotated[typing.List[Chunk], Field(default_factory=list)]
    height: float
    pageNumber: int
    pageUrl: str
    width: float

    @field_validator("chunks", mode="before")
    @classmethod
    def chunks_none(cls, v: typing.Optional[typing.List[Chunk]]):
        return [] if v is None else v

    def get_extract(self) -> typing.Dict[str, typing.Any]:
        page_dict = self.model_dump(exclude_none=True)

        if "chunks" in page_dict:
            page_dict.pop("chunks")

        return page_dict


class DocumentPart(BaseModel):
    first_page: int = Field(alias="firstPage", ge=1)
    last_page: int = Field(alias="lastPage", ge=1)
    first_chunk: int = Field(alias="firstChunk", ge=0)
    chunk_count: int = Field(alias="chunkCount", ge=1)
    file_summary: typing.Optional[str] = Field(None, alias="fileSummary")
    file_keywords: typing.Optional[str] = Field(None, alias="fileKeywords")
    custom_document_outputs: typing.Optional[typing.Dict[str, typing.Any]] = Field(None, alias="customDocumentOutputs")


class XRayDocument(BaseModel):
    chunks: typing.List[Chunk]
    customDocumentOutputs: typing.Optional[typing.Dict[str, typing.Any]] = None
    documentPages: Annotated[typing.List[DocumentPage], Field(default_factory=list)]
    documentParts: typing.Optional[typing.List[DocumentPart]] = None
    sourceUrl: str
    fileKeywords: typing.Optional[str] = None
    fileName: typing.Optional[str] = None
    fileType: typing.Optional[str] = None
    fileSummary: typing.Optional[str] = None
    language: typing.Optional[str] = None

    @staticmethod
    def from_request(
        base_url: str, cache_dir: Path, req: "DocumentRequest", upload: typing.Optional[Upload] = None
    ) -> "XRayDocument":
        doc = GroundXDocument(base_url=base_url, document_id=req.document_id, task_id=req.task_id)
        return doc.xray(cache_dir=cache_dir, upload=upload, clear_cache=req.clear_cache)

    @model_validator(mode="after")
    def validate_parts(self) -> "XRayDocument":
        parts = self.documentParts
        if parts is None:
            return self
        if len(parts) < 2:
            raise ValueError("a combined X-Ray needs at least two documents")
        page, chunk = parts[0].first_page, parts[0].first_chunk
        if page == 1 and chunk != 0:
            raise ValueError("unexpected chunks before first document")
        if any(p.pageNumber != i for i, p in enumerate(self.documentPages, 1)):
            raise ValueError("document pages out of order")
        if any(n >= page for c in self.chunks[:chunk] for n in c.pageNumbers):
            raise ValueError("cover includes document chunks")
        for part in parts:
            if page != part.first_page or chunk != part.first_chunk or part.last_page < page:
                raise ValueError("noncontiguous document parts")
            end = chunk + part.chunk_count
            if any(not page <= n <= part.last_page for c in self.chunks[chunk:end] for n in c.pageNumbers):
                raise ValueError("chunk outside document part")
            page, chunk = part.last_page + 1, end
        if page != len(self.documentPages) + 1 or chunk != len(self.chunks):
            raise ValueError("incomplete document parts")
        return self

    def for_part(self, part: DocumentPart) -> "XRayDocument":
        return self.model_copy(
            update={
                "documentParts": None,
                "documentPages": self.documentPages[part.first_page - 1 : part.last_page],
                "chunks": self.chunks[part.first_chunk : part.first_chunk + part.chunk_count],
                "fileSummary": part.file_summary,
                "fileKeywords": part.file_keywords,
                "customDocumentOutputs": part.custom_document_outputs,
            }
        )

    def select(self, first_page: typing.Optional[int]) -> "XRayDocument":
        if self.documentParts is None and first_page is None:
            return self
        for part in self.documentParts or []:
            if part.first_page == first_page:
                return self.for_part(part)
        raise ValueError("select a document part by its first_page")

    @classmethod
    def download(
        cls,
        gx_doc: GroundXDocument,
        cache_dir: Path,
        upload: typing.Optional[Upload] = None,
        clear_cache: bool = False,
        is_test: bool = False,
        base: typing.Optional[str] = None,
        *,
        xray_url: typing.Optional[str] = None,
        api_key: typing.Optional[str] = None,
        customer_key: typing.Optional[str] = None,
        trusted_file_roots: typing.Sequence[str] = (),
    ) -> "XRayDocument":
        if customer_key and not api_key:
            raise ValueError("customer_key requires api_key")
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file = cache_dir / f"{gx_doc.document_id}-xray.json"

        if xray_url is None and not clear_cache and cache_file.exists():
            try:
                with cache_file.open("r", encoding="utf-8") as f:
                    payload = json.load(f)

                return cls(**payload)
            except Exception as e:
                raise RuntimeError(f"Error loading cached X-ray JSON from {cache_file}: {e}")

        if upload and xray_url is None:
            path = gx_doc.xray_path()
            ru = upload.get_object(
                path,
                connect_timeout_seconds=OBJECT_STORE_CONNECT_TIMEOUT_SECONDS,
                read_timeout_seconds=OBJECT_STORE_READ_TIMEOUT_SECONDS,
                total_timeout_seconds=OBJECT_STORE_TOTAL_TIMEOUT_SECONDS,
            )
            if ru:
                try:
                    payload = json.loads(ru.decode("utf-8"))
                    return cls(**payload)
                except Exception as e:
                    raise RuntimeError(f"Error decoding X-ray JSON bytes from {path}: {e}")

        url = xray_url if xray_url is not None else gx_doc.xray_url(base=base)
        safe_url = redacted_file_url(url)
        try:
            resp = bounded_file_get(
                url,
                operation="X-ray JSON",
                api_key=api_key,
                customer_key=customer_key,
                trusted_file_roots=trusted_file_roots,
            )
            resp.raise_for_status()
        except requests.RequestException as e:
            raise RuntimeError(f"Error fetching X-ray JSON from {safe_url}: {e}")
        except RuntimeError as e:
            raise RuntimeError(f"Error fetching X-ray JSON from {safe_url}: {e}") from e

        try:
            payload = resp.json()
        except ValueError as e:
            raise RuntimeError(f"Invalid JSON returned from {safe_url}: {e}")

        if is_test is False and xray_url is None:
            try:
                with cache_file.open("w", encoding="utf-8") as f:
                    json.dump(payload, f)
            except Exception as e:
                raise RuntimeError(f"Failed to write X-ray JSON cache to {cache_file}: {e}")

        try:
            return cls(**payload)
        except ValidationError as error:
            if xray_url is not None or api_key or trusted_file_roots:
                raise ValidationError.from_exception_data(
                    cls.__name__,
                    typing.cast(typing.List[InitErrorDetails], error.errors(include_input=False)),
                    hide_input=True,
                ) from None
            raise

    def get_extract(self) -> typing.Dict[str, typing.Any]:
        xray_dict = self.model_dump(by_alias=True, exclude_none=True)

        chunks_list: typing.List[typing.Dict[str, typing.Any]] = []
        for c in self.chunks:
            chunks_list.append(c.get_extract())
        xray_dict["chunks"] = chunks_list

        pages_list: typing.List[typing.Dict[str, typing.Any]] = []
        for p in self.documentPages:
            pages_list.append(p.get_extract())
        xray_dict["documentPages"] = pages_list

        return xray_dict
