import math
import os
import time
import typing
from types import SimpleNamespace

import pytest

import groundx.extract.services.upload as upload_module
from groundx.extract.services.upload import TimeoutClientCache, Upload, validate_upload_timeouts
from groundx.extract.settings.settings import ContainerUploadSettings


@pytest.mark.skipif(os.environ.get("GROUNDX_IMAGE_LINK_LOCAL_TESTS") != "1", reason="local Go/Redis verification")
def test_file_links_interoperate_with_go_on_real_redis(tmp_path: typing.Any, monkeypatch: pytest.MonkeyPatch) -> None:
    import socket
    import subprocess

    import redis

    go_root = os.environ["CASHBOT_GO_ROOT"]
    source = tmp_path / "main.go"
    source.write_text('''package main
import("context";"fmt";"net/http";"os";"time"
"github.com/eyelevelai/cashbot-go/pkg/config"
"github.com/eyelevelai/cashbot-go/pkg/fileaccess"
fa "github.com/eyelevelai/cashbot-go/pkg/model/fileaccess"
"github.com/eyelevelai/cashbot-go/pkg/model/shared"
"github.com/eyelevelai/cashbot-go/pkg/session")
type signer struct{mode string}
func(s signer)Sign(context.Context,string,string,time.Duration,http.Header,bool)(shared.FileGrant,error){
 if s.mode=="hit"{return shared.FileGrant{},fmt.Errorf("unexpected signing")}
 if s.mode=="wait"{fmt.Fprintln(os.Stderr,"signing");time.Sleep(250*time.Millisecond)}
 return shared.FileGrant{URL:"https://native.test/files/page.jpg?X-Amz-Signature=go",ExpiresAt:time.Now().Add(300*time.Second)},nil
}
func main(){
 c,e:=session.NewClient(config.Redis{Addr:os.Args[1],NotCluster:true},"image-link-test");if e!=nil{panic(e)};defer c.Close()
 ctx:=fileaccess.WithImageLinkCache(context.Background(),c,"doc","task")
 g,e:=fileaccess.SignImage(ctx,signer{os.Args[2]},config.Upload{Service:"s3",Bucket:"files",Region:"us-east-1"},"layout/raw/dev/task/doc/1.jpg",fa.Effective{Mode:fa.Public,URLTTLSeconds:300})
 if e!=nil{panic(e)};fmt.Println(g.URL)
}''')
    binary = tmp_path / "links"
    subprocess.run(["go", "build", "-o", str(binary), str(source)], cwd=go_root, check=True, timeout=120)
    with socket.socket() as address:
        address.bind(("127.0.0.1", 0))
        port = address.getsockname()[1]
    server = subprocess.Popen(["redis-server", "--bind", "127.0.0.1", "--port", str(port), "--save", "", "--appendonly", "no", "--dir", str(tmp_path)], stdout=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C"})
    client = typing.cast(typing.Any, redis.Redis(host="127.0.0.1", port=port, socket_connect_timeout=0.2, socket_timeout=1))
    upload = Upload.__new__(Upload)
    upload.settings = typing.cast(typing.Any, SimpleNamespace(upload=ContainerUploadSettings(
        base_domain="native.test", bucket="files", type="s3", region="us-east-1", url="https://files.test",
    )))
    reference = "https://files.test/layout/raw/dev/task/doc/1.jpg"
    cache_key = "file-access/{0cba857779806b0fc1a68f2a7faaba275f1be17a01a1e0b22fc8a78864855615}/image-link"
    python_url = "https://native.test/files/page.jpg?X-Amz-Signature=python"
    def go(mode: str) -> str:
        return subprocess.check_output([str(binary), f"127.0.0.1:{port}", mode], cwd=go_root, text=True, timeout=10).strip()
    def signed(_reference: str, _ttl: int) -> typing.Tuple[str, int]:
        return python_url, int(time.time() * 1000) + 300000
    def links() -> typing.Any:
        return upload_module.FileLinkCache(upload, client, "doc", "task", "public", 300)
    try:
        deadline = time.monotonic() + 5
        while True:
            try:
                client.ping()
                break
            except redis.ConnectionError:
                assert time.monotonic() < deadline, "local Redis did not start"
                time.sleep(0.02)
        monkeypatch.setattr(upload, "sign_get", signed)
        assert int(client.info("server")["process_id"]) == server.pid
        assert links().sign_get(reference)[0] == python_url
        assert go("hit") == python_url
        client.delete(cache_key)
        go_url = go("sign")
        assert links().sign_get(reference)[0] == go_url
        client.delete(cache_key)
        def contended(_reference: str, _ttl: int) -> typing.Tuple[str, int]:
            assert go("sign") == go_url
            return signed(_reference, _ttl)
        monkeypatch.setattr(upload, "sign_get", contended)
        assert links().sign_get(reference)[0] == go_url
        client.delete(cache_key)
        monkeypatch.setattr(upload, "sign_get", signed)
        with subprocess.Popen([str(binary), f"127.0.0.1:{port}", "wait"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as other:
            assert other.stderr is not None and other.stderr.readline().strip() == "signing"
            assert links().sign_get(reference)[0] == python_url
            output, error = other.communicate(timeout=10)
            assert other.returncode == 0 and output.strip() == python_url, error
        assert 0 < typing.cast(int, client.pttl(cache_key)) <= 240000
    finally:
        client.close()
        server.terminate()
        server.wait(timeout=5)


@pytest.mark.parametrize("cached", ["hit", "expired", "outage", "miss"])
def test_file_links_reuse_valid_urls_and_fall_back_to_signing(cached: str) -> None:
    import json

    cached_url = "https://native.test/files/page.jpg?X-Amz-Signature=cached"
    fresh_url = "https://native.test/files/page.jpg?X-Amz-Signature=fresh"
    calls: list[str] = []
    entries = {}
    if cached in ("hit", "expired"):
        entries["value"] = json.dumps({"url": cached_url, "expires_at_ms": 400000 if cached == "hit" else 100000})

    class Cache:
        def get(self, key: str) -> typing.Optional[str]:
            assert key == "file-access/{0cba857779806b0fc1a68f2a7faaba275f1be17a01a1e0b22fc8a78864855615}/image-link"
            calls.append(key)
            if cached == "outage":
                raise ConnectionError("unavailable")
            return entries.get("value")

        def set(self, key: str, value: str, *, nx: bool, px: int) -> bool:
            assert nx and px == 240000
            if "value" in entries:
                return False
            entries["value"] = value
            return True

    upload = Upload.__new__(Upload)
    upload.settings = typing.cast(typing.Any, SimpleNamespace(upload=ContainerUploadSettings(
        base_domain="native.test", bucket="files", type="s3", region="us-east-1", url="https://files.test",
        storage_endpoint="https://store.internal.test",
    )))
    signed: list[str] = []

    def sign(reference: str, ttl_seconds: int) -> typing.Tuple[str, int]:
        signed.append(reference)
        assert ttl_seconds == 300
        return fresh_url, 400000

    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(upload, "sign_get", sign)
        patcher.setattr(time, "time", lambda: 100.0)
        links = upload_module.FileLinkCache(upload, Cache(), "doc", "task", "public", 300)
        reference = "https://files.test/layout/raw/dev/task/doc/1.jpg"
        assert links.sign_get(reference)[0] == (cached_url if cached == "hit" else fresh_url)
        assert links.sign_get(reference)[0] == (cached_url if cached == "hit" else fresh_url)
    assert len(signed) == (0 if cached == "hit" else 2 if cached in ("expired", "outage") else 1)
    if cached == "outage":
        assert len(calls) == 1


@pytest.mark.parametrize("reference, expected", [
    ("https://files.test/prefix/layout/page.jpg", "layout/page.jpg"),
    ("https://old.test/layout/page.jpg", "layout/page.jpg"),
    ("http://old.test/layout/page.jpg", "layout/page.jpg"),
    ("https://OLD.test:443/layout/page.jpg", "layout/page.jpg"),
    ("https://old.test/deeper/layout/page.jpg", "layout/page.jpg"),
    ("https://files.test/prefix//literal%252F+name.jpg", "/literal%252F+name.jpg"),
    ("https://old.test/file/name.jpg?literal=value", "file/name.jpg?literal=value"),
    ("https://old.test:444/layout/page.jpg", None),
    ("https://old.test.other/layout/page.jpg", None),
    ("https://files.test/prefix-other/layout/page.jpg", None),
    ("https://user@old.test/layout/page.jpg", None),
    ("https://old.test/layout/page.jpg?X-Amz-Signature=example", None),
    ("https://old.test/_groundx/file-link/signed-token", None),
    ("s3://files/layout/page.jpg", "layout/page.jpg"),
    ("s3://other/layout/page.jpg", None),
])
def test_upload_resolves_only_configured_storage_roots(reference: str, expected: typing.Optional[str]) -> None:
    upload = Upload.__new__(Upload)
    upload.settings = typing.cast(typing.Any, SimpleNamespace(upload=ContainerUploadSettings(
        base_domain="storage.test", bucket="files", type="s3", url="https://files.test/prefix/",
        url_aliases=["https://old.test", "https://old.test/deeper"],
    )))
    assert upload.storage_key(reference) == expected


@pytest.mark.parametrize("alias", ["https://user:pass@old.test", "https://old.test?query=1", "https://old.test#fragment", "https://old.test:bad", "https://old.test:", "file:///tmp/files", "https://old.test/\npath"])
def test_upload_rejects_invalid_storage_aliases(alias: str) -> None:
    with pytest.raises(ValueError):
        ContainerUploadSettings(base_domain="storage.test", bucket="files", type="s3", url="https://files.test", url_aliases=[alias])


class _Client:
    def __init__(self) -> None:
        self.kwargs: typing.Dict[str, typing.Any] = {}
        self.put_calls = 0

    def get_object(self, url: str, **kwargs: typing.Any) -> typing.Optional[bytes]:
        self.url = url
        self.kwargs = kwargs
        return b"workflow"

    def get_object_and_metadata(
        self,
        url: str,
        **kwargs: typing.Any,
    ) -> typing.Tuple[bytes, typing.Dict[str, str]]:
        self.url = url
        self.kwargs = kwargs
        return b"workflow", {"ETag": '"version"'}

    def head_object(
        self,
        url: str,
        **kwargs: typing.Any,
    ) -> typing.Dict[str, str]:
        self.url = url
        self.kwargs = kwargs
        return {"ETag": '"version"'}

    def put_json_stream(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str,
        **kwargs: typing.Any,
    ) -> None:
        self.put_calls += 1
        self.kwargs = kwargs

    def provision_bucket(self) -> None:
        self.provisioned = True


class _CachedClient:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def test_upload_forwards_network_timeout_budget() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    upload.put_json_stream(
        "eyelevel",
        "trace.json",
        b"{}",
        "application/json",
        connect_timeout_seconds=0.2,
        read_timeout_seconds=0.5,
        total_timeout_seconds=0.8,
    )

    assert client.kwargs == {
        "connect_timeout_seconds": 0.2,
        "read_timeout_seconds": 0.5,
        "total_timeout_seconds": 0.8,
    }


def test_upload_forwards_preferred_transport_total_timeout() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    upload.put_json_stream(
        "eyelevel",
        "trace.json",
        b"{}",
        "application/json",
        connect_timeout_seconds=0.2,
        read_timeout_seconds=0.5,
        transport_total_timeout_seconds=0.8,
    )

    assert client.kwargs == {
        "connect_timeout_seconds": 0.2,
        "read_timeout_seconds": 0.5,
        "transport_total_timeout_seconds": 0.8,
    }


def test_upload_forwards_an_immutable_copy_of_object_tags() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)
    object_tags = {
        "groundx-artifact-class": "extraction-private-evidence",
    }

    upload.put_json_stream(
        "eyelevel",
        "trace.json",
        b"{}",
        "application/json",
        object_tags=object_tags,
    )
    object_tags["groundx-artifact-class"] = "ordinary"

    forwarded = client.kwargs["object_tags"]
    assert dict(forwarded) == {
        "groundx-artifact-class": "extraction-private-evidence",
    }
    with pytest.raises(TypeError):
        forwarded["groundx-artifact-class"] = "ordinary"


def test_upload_without_object_tags_preserves_the_existing_call_shape() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    upload.put_json_stream(
        "eyelevel",
        "trace.json",
        b"{}",
        "application/json",
    )

    assert client.kwargs == {}


@pytest.mark.parametrize(
    "object_tags, message",
    [
        ({"": "value"}, "keys must be nonempty"),
        ({"key": ""}, "values must be nonempty"),
        ({"x" * 129: "value"}, "keys must be at most 128"),
        ({"key": "x" * 257}, "values must be at most 256"),
        ({"unsafe&key": "value"}, "keys contain unsupported characters"),
        ({"key": "unsafe\nvalue"}, "values contain unsupported characters"),
        ({typing.cast(str, 1): "value"}, "keys and values must be strings"),
        ({"key": typing.cast(str, 1)}, "keys and values must be strings"),
        ({f"key-{index}": "value" for index in range(11)}, "at most 10"),
    ],
)
def test_upload_rejects_invalid_object_tags_before_storage_io(
    object_tags: typing.Mapping[str, str],
    message: str,
) -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    with pytest.raises(ValueError, match=message):
        upload.put_json_stream(
            "eyelevel",
            "trace.json",
            b"{}",
            "application/json",
            object_tags=object_tags,
        )

    assert client.put_calls == 0


def test_put_rejects_both_legacy_and_transport_total_timeouts() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    with pytest.raises(ValueError, match="mutually exclusive"):
        upload.put_json_stream(
            "eyelevel",
            "trace.json",
            b"{}",
            "application/json",
            connect_timeout_seconds=0.2,
            read_timeout_seconds=0.5,
            total_timeout_seconds=0.8,
            transport_total_timeout_seconds=0.8,
        )


def test_upload_provisions_bucket_only_when_explicitly_requested() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    upload.provision_bucket()

    assert client.provisioned


def test_upload_forwards_object_read_timeout_budget() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    body = upload.get_object(
        "s3://eyelevel/workflow.yaml",
        connect_timeout_seconds=0.2,
        read_timeout_seconds=0.5,
        total_timeout_seconds=0.8,
    )

    assert body == b"workflow"
    assert client.url == "s3://eyelevel/workflow.yaml"
    assert client.kwargs == {
        "connect_timeout_seconds": 0.2,
        "read_timeout_seconds": 0.5,
        "total_timeout_seconds": 0.8,
    }


def test_upload_preserves_unbounded_object_read_call() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    body = upload.get_object("s3://eyelevel/workflow.yaml")

    assert body == b"workflow"
    assert client.kwargs == {}


def test_upload_forwards_metadata_read_timeout_budget() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    result = upload.get_object_and_metadata(
        "s3://eyelevel/workflow.yaml",
        connect_timeout_seconds=0.2,
        read_timeout_seconds=0.5,
        total_timeout_seconds=0.8,
    )

    assert result == (b"workflow", {"ETag": '"version"'})
    assert client.kwargs == {
        "connect_timeout_seconds": 0.2,
        "read_timeout_seconds": 0.5,
        "total_timeout_seconds": 0.8,
    }


def test_upload_forwards_head_transport_timeout_bounds() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    result = upload.head_object(
        "s3://eyelevel/workflow.yaml",
        connect_timeout_seconds=0.2,
        read_timeout_seconds=0.5,
    )

    assert result == {"ETag": '"version"'}
    assert client.kwargs == {
        "connect_timeout_seconds": 0.2,
        "read_timeout_seconds": 0.5,
    }


def test_upload_preserves_unbounded_metadata_and_head_calls() -> None:
    client = _Client()
    upload = Upload.__new__(Upload)
    upload.client = typing.cast(typing.Any, client)

    upload.get_object_and_metadata("s3://eyelevel/workflow.yaml")
    assert client.kwargs == {}

    upload.head_object("s3://eyelevel/workflow.yaml")
    assert client.kwargs == {}


def test_timeout_client_cache_closes_evicted_client_after_last_lease() -> None:
    cache = TimeoutClientCache(lambda client: client.close())
    created: typing.List[_CachedClient] = []

    def create_client() -> _CachedClient:
        client = _CachedClient()
        created.append(client)
        return client

    first_lease = cache.lease((0.2, 0.5, 0.8), create_client)
    second_lease = cache.lease((0.2, 0.5, 0.8), create_client)
    with first_lease as first:
        with second_lease as second:
            assert first is second
            for total in range(1, 10):
                with cache.lease((0.2, 0.5, float(total)), create_client):
                    pass
            assert not first.closed
        assert not first.closed

    assert first.closed


@pytest.mark.parametrize("invalid", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize(
    "component",
    [
        "connect_timeout_seconds",
        "read_timeout_seconds",
        "total_timeout_seconds",
    ],
)
def test_upload_timeout_components_must_be_finite(
    component: str,
    invalid: float,
) -> None:
    values = {
        "connect_timeout_seconds": 0.2,
        "read_timeout_seconds": 0.5,
        "total_timeout_seconds": 0.8,
    }
    values[component] = invalid

    with pytest.raises(ValueError, match="finite"):
        validate_upload_timeouts(**values)
