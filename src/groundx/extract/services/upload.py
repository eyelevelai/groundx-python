import contextlib
import hashlib
import json
import math
import re
import struct
import threading
import time
import typing
from collections import OrderedDict
from datetime import datetime, timezone
from types import MappingProxyType
from urllib.parse import parse_qs, urlsplit

from ..settings.settings import ContainerSettings
from .http import is_file_grant, is_native_signed_url
from .logger import Logger

OBJECT_STORE_CONNECT_TIMEOUT_SECONDS = 5.0
OBJECT_STORE_READ_TIMEOUT_SECONDS = 20.0
OBJECT_STORE_TOTAL_TIMEOUT_SECONDS = 25.0
MAX_CACHED_TIMEOUT_CLIENTS = 8
MAX_OBJECT_TAGS = 10
MAX_OBJECT_TAG_KEY_LENGTH = 128
MAX_OBJECT_TAG_VALUE_LENGTH = 256
OBJECT_TAG_SAFE_PATTERN = re.compile(r"^[A-Za-z0-9 _.:/=+\-@]+$")


def _signed_get_result(url: str) -> typing.Tuple[str, int]:
    query = parse_qs(urlsplit(url).query)
    if "X-Amz-Date" in query:
        issued = datetime.strptime(query["X-Amz-Date"][0], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        expires = int(issued.timestamp()) + int(query["X-Amz-Expires"][0])
    else:
        expires = int(query["Expires"][0])
    return url, expires * 1000


class FileLinkCache:
    """Reuse authorized native GETs using the process's existing Redis client."""

    def __init__(self, upload: "Upload", cache: typing.Any, document_id: str, task_id: str, mode: str, ttl_seconds: int) -> None:
        self.upload = upload
        self.cache = cache if document_id and task_id else None
        self.document_id, self.task_id, self.mode = document_id, task_id, mode
        self.ttl_seconds = ttl_seconds

    def _read(self, key: str) -> typing.Optional[typing.Tuple[str, int]]:
        if self.cache is None:
            return None
        try:
            raw = self.cache.get(key)
            if raw is None:
                return None
            if len(raw) > 8192:
                return None
            value = json.loads(raw)
            url, expiry = value["url"], int(value["expires_at_ms"])
            if urlsplit(url).scheme == "https" and is_native_signed_url(url) and expiry > int(time.time() * 1000) + 60000:
                return url, expiry
        except Exception:
            self.cache = None
        return None

    def sign_get(self, reference: str) -> typing.Tuple[str, int]:
        if self.cache is None:
            return self.upload.sign_get(reference, self.ttl_seconds)
        settings = self.upload.settings.upload
        key = self.upload.storage_key(reference)
        if not key:
            raise ValueError("native GET reference is not in this store")
        region = "us-east-1" if settings.type == "s4" else settings.get_region() or "us-east-1"
        endpoint = settings.signing_endpoint or (settings.storage_endpoint if settings.type != "s3" else None) or ""
        endpoint = endpoint.rstrip("/")
        if not endpoint and settings.type != "s3":
            endpoint = ("https://" if settings.ssl else "http://") + settings.base_domain
        if settings.type == "s3" and endpoint in ("https://s3.amazonaws.com", f"https://s3.{region}.amazonaws.com"):
            endpoint = ""
        parts = [settings.type, endpoint, region, settings.bucket, self.document_id, self.task_id, key, self.mode, str(self.ttl_seconds)]
        digest = hashlib.sha256()
        for part in parts:
            raw = part.encode("utf-8")
            digest.update(struct.pack(">Q", len(raw)))
            digest.update(raw)
        cache_key = "file-access/{" + digest.hexdigest() + "}/image-link"
        cached = self._read(cache_key)
        if cached is not None:
            return cached
        grant = self.upload.sign_get(reference, self.ttl_seconds)
        expiry = grant[1] - int(time.time() * 1000) - 60000
        value = json.dumps({"url": grant[0], "expires_at_ms": grant[1]}, separators=(",", ":"))
        if self.cache is not None and expiry > 0 and len(value) <= 8192:
            try:
                if not self.cache.set(cache_key, value, nx=True, px=expiry):
                    return self._read(cache_key) or grant
            except Exception:
                self.cache = None
        return grant


class _TimeoutClientEntry:
    def __init__(self, client: typing.Any) -> None:
        self.client = client
        self.active_leases = 0
        self.close_pending = False
        self.closed = False


TimeoutClientKey = typing.Tuple[float, float, typing.Optional[float]]


class TimeoutClientCache:
    def __init__(self, close_client: typing.Callable[[typing.Any], None]) -> None:
        self._clients: OrderedDict[TimeoutClientKey, _TimeoutClientEntry] = OrderedDict()
        self._close_client = close_client
        self._lock = threading.Lock()

    def _get_or_create_locked(
        self,
        timeout: TimeoutClientKey,
        create_client: typing.Callable[[], typing.Any],
    ) -> typing.Tuple[_TimeoutClientEntry, typing.Optional[typing.Any]]:
        entry = self._clients.pop(timeout, None)
        if entry is None:
            entry = _TimeoutClientEntry(create_client())
        self._clients[timeout] = entry

        close_client: typing.Optional[typing.Any] = None
        if len(self._clients) > MAX_CACHED_TIMEOUT_CLIENTS:
            _, evicted = self._clients.popitem(last=False)
            close_client = self._retire_locked(evicted)
        return entry, close_client

    @staticmethod
    def _retire_locked(entry: _TimeoutClientEntry) -> typing.Optional[typing.Any]:
        entry.close_pending = True
        if entry.active_leases == 0 and not entry.closed:
            entry.closed = True
            return entry.client
        return None

    def _close_safely(self, client: typing.Optional[typing.Any]) -> None:
        if client is None:
            return
        try:
            self._close_client(client)
        except Exception:
            pass

    @contextlib.contextmanager
    def lease(
        self,
        timeout: TimeoutClientKey,
        create_client: typing.Callable[[], typing.Any],
    ) -> typing.Iterator[typing.Any]:
        with self._lock:
            entry, close_client = self._get_or_create_locked(timeout, create_client)
            entry.active_leases += 1
        self._close_safely(close_client)

        try:
            yield entry.client
        finally:
            close_client = None
            with self._lock:
                entry.active_leases -= 1
                if entry.close_pending:
                    close_client = self._retire_locked(entry)
            self._close_safely(close_client)


@typing.runtime_checkable
class UploadClient(typing.Protocol):
    def provision_bucket(self) -> None: ...

    def sign_get(self, key: str, ttl_seconds: int) -> typing.Tuple[str, int]: ...

    def get_object(
        self,
        url: str,
        *,
        connect_timeout_seconds: typing.Optional[float] = None,
        read_timeout_seconds: typing.Optional[float] = None,
        total_timeout_seconds: typing.Optional[float] = None,
    ) -> typing.Optional[bytes]: ...

    def get_object_and_metadata(
        self,
        url: str,
        *,
        connect_timeout_seconds: typing.Optional[float] = None,
        read_timeout_seconds: typing.Optional[float] = None,
        total_timeout_seconds: typing.Optional[float] = None,
    ) -> typing.Optional[typing.Tuple[bytes, typing.Dict[str, str]]]: ...

    def head_object(
        self,
        url: str,
        *,
        connect_timeout_seconds: typing.Optional[float] = None,
        read_timeout_seconds: typing.Optional[float] = None,
    ) -> typing.Optional[typing.Dict[str, str]]: ...

    def put_object(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> None: ...

    def put_json_stream(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
        *,
        connect_timeout_seconds: typing.Optional[float] = None,
        read_timeout_seconds: typing.Optional[float] = None,
        total_timeout_seconds: typing.Optional[float] = None,
        transport_total_timeout_seconds: typing.Optional[float] = None,
        object_tags: typing.Optional[typing.Mapping[str, str]] = None,
    ) -> None: ...


class Upload:
    def sign_get(self, reference: str, ttl_seconds: int) -> typing.Tuple[str, int]:
        """Sign an owned storage reference after the caller's authorization checks."""
        key = self.storage_key(reference)
        if not key or not 1 <= ttl_seconds <= 604800:
            raise ValueError("invalid native GET reference or lifetime")
        return self.client.sign_get(key, ttl_seconds)

    def storage_key(self, reference: str) -> typing.Optional[str]:
        """Resolve an unsigned reference in this store without changing its key."""
        if is_file_grant(reference) or any(char.isspace() for char in reference) or "\\" in reference:
            return None
        settings = self.settings.upload
        try:
            target = urlsplit(reference)
            if target.username is not None or target.password is not None:
                return None
            if target.scheme == "s3":
                if target.netloc == settings.bucket and not target.query and not target.fragment:
                    return target.path[1:] or None
                return None
            if target.scheme not in ("http", "https") or not target.hostname:
                return None
            for raw in sorted([settings.url, *getattr(settings, "url_aliases", [])], key=lambda root: len(urlsplit(root).path), reverse=True):
                root = urlsplit(raw)
                if root.username is not None or root.password is not None or root.query or root.fragment:
                    continue
                same_origin = target.scheme == root.scheme and (
                    target.port or (443 if target.scheme == "https" else 80)
                ) == (root.port or (443 if root.scheme == "https" else 80))
                historical_http = root.scheme == "https" and target.scheme == "http" and target.netloc.lower() == root.netloc.lower()
                prefix = root.path.rstrip("/") + "/"
                if target.hostname == root.hostname and (same_origin or historical_http) and target.path.startswith(prefix):
                    key = target.path[len(prefix):]
                    if target.query:
                        key += "?" + target.query
                    if target.fragment:
                        key += "#" + target.fragment
                    return key or None
        except ValueError:
            return None
        return None

    def __init__(
        self,
        settings: ContainerSettings,
        logger: Logger,
    ) -> None:
        self.client: UploadClient
        self.settings = settings
        self.logger = logger
        self.link_cache_client: typing.Any = None

        self.logger.info_msg(f"upload type [{self.settings.upload.type}] [{self.settings.upload.bucket}]")

        if self.settings.upload.type == "minio":
            from .upload_minio import MinIOClient

            self.client = MinIOClient(self.settings, self.logger)
        elif self.settings.upload.type == "s3":
            from .upload_s3 import S3Client

            self.client = S3Client(self.settings, self.logger)
        elif self.settings.upload.type == "s4":
            from .upload_s4 import S4Client

            self.client = S4Client(self.settings, self.logger)
        else:
            raise Exception(f"unsupported upload.type [{self.settings.upload.type}]")

    def get_object(
        self,
        url: str,
        *,
        connect_timeout_seconds: typing.Optional[float] = None,
        read_timeout_seconds: typing.Optional[float] = None,
        total_timeout_seconds: typing.Optional[float] = None,
    ) -> typing.Optional[bytes]:
        """Read with native connect/read bounds and a cancellable body deadline."""
        timeout_kwargs: typing.Dict[str, float] = {}
        if connect_timeout_seconds is not None or read_timeout_seconds is not None or total_timeout_seconds is not None:
            timeout_kwargs = {
                "connect_timeout_seconds": typing.cast(float, connect_timeout_seconds),
                "read_timeout_seconds": typing.cast(float, read_timeout_seconds),
                "total_timeout_seconds": typing.cast(float, total_timeout_seconds),
            }
        return self.client.get_object(url, **timeout_kwargs)

    def provision_bucket(self) -> None:
        """Run backend provisioning only when the caller requests it."""
        self.client.provision_bucket()

    def get_object_and_metadata(
        self,
        url: str,
        *,
        connect_timeout_seconds: typing.Optional[float] = None,
        read_timeout_seconds: typing.Optional[float] = None,
        total_timeout_seconds: typing.Optional[float] = None,
    ) -> typing.Optional[typing.Tuple[bytes, typing.Dict[str, str]]]:
        """Read body and metadata with the complete GET timeout contract."""
        timeout_kwargs: typing.Dict[str, float] = {}
        if connect_timeout_seconds is not None or read_timeout_seconds is not None or total_timeout_seconds is not None:
            timeout_kwargs = {
                "connect_timeout_seconds": typing.cast(float, connect_timeout_seconds),
                "read_timeout_seconds": typing.cast(float, read_timeout_seconds),
                "total_timeout_seconds": typing.cast(float, total_timeout_seconds),
            }
        return self.client.get_object_and_metadata(url, **timeout_kwargs)

    def head_object(
        self,
        url: str,
        *,
        connect_timeout_seconds: typing.Optional[float] = None,
        read_timeout_seconds: typing.Optional[float] = None,
    ) -> typing.Optional[typing.Dict[str, str]]:
        """Read metadata with native connect/read bounds, not a hard total."""
        timeout_kwargs: typing.Dict[str, float] = {}
        if connect_timeout_seconds is not None or read_timeout_seconds is not None:
            timeout_kwargs = {
                "connect_timeout_seconds": typing.cast(float, connect_timeout_seconds),
                "read_timeout_seconds": typing.cast(float, read_timeout_seconds),
            }
        return self.client.head_object(url, **timeout_kwargs)

    def put_object(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> None:
        self.client.put_object(bucket, key, data, content_type)

    def put_json_stream(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
        *,
        connect_timeout_seconds: typing.Optional[float] = None,
        read_timeout_seconds: typing.Optional[float] = None,
        total_timeout_seconds: typing.Optional[float] = None,
        transport_total_timeout_seconds: typing.Optional[float] = None,
        object_tags: typing.Optional[typing.Mapping[str, str]] = None,
    ) -> None:
        """Write with transport-native bounds, not a hard wall-clock deadline.

        ``transport_total_timeout_seconds`` names the preferred transport
        setting. ``total_timeout_seconds`` remains a compatibility alias.
        Neither is a Python hard deadline; S3 supports only connect/read bounds.
        """
        transport_total = resolve_transport_total_timeout(
            total_timeout_seconds=total_timeout_seconds,
            transport_total_timeout_seconds=transport_total_timeout_seconds,
        )
        frozen_object_tags = freeze_object_tags(object_tags)
        timeout_kwargs: typing.Dict[str, typing.Any] = {}
        if connect_timeout_seconds is not None or read_timeout_seconds is not None or transport_total is not None:
            timeout_kwargs = {
                "connect_timeout_seconds": typing.cast(float, connect_timeout_seconds),
                "read_timeout_seconds": typing.cast(float, read_timeout_seconds),
            }
            if transport_total_timeout_seconds is not None:
                timeout_kwargs["transport_total_timeout_seconds"] = typing.cast(
                    float,
                    transport_total,
                )
            elif total_timeout_seconds is not None:
                timeout_kwargs["total_timeout_seconds"] = typing.cast(
                    float,
                    transport_total,
                )
        if frozen_object_tags is not None:
            timeout_kwargs["object_tags"] = frozen_object_tags
        self.client.put_json_stream(
            bucket,
            key,
            data,
            content_type,
            **timeout_kwargs,
        )


def freeze_object_tags(
    object_tags: object,
) -> typing.Optional[typing.Mapping[str, str]]:
    """Validate and detach optional object tags before storage I/O."""
    if object_tags is None:
        return None
    if not isinstance(object_tags, typing.Mapping):
        raise ValueError("object_tags must be a mapping")

    raw_tags = typing.cast(typing.Mapping[object, object], object_tags)
    items = tuple(raw_tags.items())
    if not items:
        return None
    if len(items) > MAX_OBJECT_TAGS:
        raise ValueError(f"object_tags supports at most {MAX_OBJECT_TAGS} tags")

    validated_items: typing.List[typing.Tuple[str, str]] = []
    for key, value in items:
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("object tag keys and values must be strings")
        if not key:
            raise ValueError("object tag keys must be nonempty")
        if not value:
            raise ValueError("object tag values must be nonempty")
        if len(key) > MAX_OBJECT_TAG_KEY_LENGTH:
            raise ValueError(f"object tag keys must be at most {MAX_OBJECT_TAG_KEY_LENGTH} characters")
        if len(value) > MAX_OBJECT_TAG_VALUE_LENGTH:
            raise ValueError(f"object tag values must be at most {MAX_OBJECT_TAG_VALUE_LENGTH} characters")
        if OBJECT_TAG_SAFE_PATTERN.fullmatch(key) is None:
            raise ValueError("object tag keys contain unsupported characters")
        if OBJECT_TAG_SAFE_PATTERN.fullmatch(value) is None:
            raise ValueError("object tag values contain unsupported characters")
        validated_items.append((key, value))

    return MappingProxyType(dict(sorted(validated_items)))


def validate_upload_timeouts(
    *,
    connect_timeout_seconds: typing.Optional[float],
    read_timeout_seconds: typing.Optional[float],
    total_timeout_seconds: typing.Optional[float],
) -> typing.Optional[typing.Tuple[float, float, float]]:
    values = (
        connect_timeout_seconds,
        read_timeout_seconds,
        total_timeout_seconds,
    )
    if all(value is None for value in values):
        return None
    if any(value is None for value in values):
        raise ValueError("connect, read, and total upload timeouts are all required")
    connect = typing.cast(float, connect_timeout_seconds)
    read = typing.cast(float, read_timeout_seconds)
    total = typing.cast(float, total_timeout_seconds)
    if not all(math.isfinite(value) for value in (connect, read, total)):
        raise ValueError("upload timeouts must be finite")
    if connect <= 0 or read <= 0 or total <= 0:
        raise ValueError("upload timeouts must be positive")
    if connect + read > total:
        raise ValueError("connect and read upload timeouts exceed total timeout")
    return connect, read, total


def validate_transport_timeouts(
    *,
    connect_timeout_seconds: typing.Optional[float],
    read_timeout_seconds: typing.Optional[float],
) -> typing.Optional[typing.Tuple[float, float]]:
    values = (connect_timeout_seconds, read_timeout_seconds)
    if all(value is None for value in values):
        return None
    if any(value is None for value in values):
        raise ValueError("connect and read upload timeouts are both required")
    connect = typing.cast(float, connect_timeout_seconds)
    read = typing.cast(float, read_timeout_seconds)
    if not all(math.isfinite(value) for value in (connect, read)):
        raise ValueError("upload timeouts must be finite")
    if connect <= 0 or read <= 0:
        raise ValueError("upload timeouts must be positive")
    return connect, read


def resolve_transport_total_timeout(
    *,
    total_timeout_seconds: typing.Optional[float],
    transport_total_timeout_seconds: typing.Optional[float],
) -> typing.Optional[float]:
    if total_timeout_seconds is not None and transport_total_timeout_seconds is not None:
        raise ValueError("total_timeout_seconds and transport_total_timeout_seconds are mutually exclusive")
    if transport_total_timeout_seconds is not None:
        return transport_total_timeout_seconds
    return total_timeout_seconds
