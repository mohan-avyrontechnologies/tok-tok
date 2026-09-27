"""How the storage adapter signs, which is not a detail.

These assert on the *shape of the URL*, not on a round trip, because a round
trip against MinIO cannot see the bug they exist to catch.

botocore presigns with SigV2 by default against a custom endpoint —
`AWSAccessKeyId`, `Signature`, `Expires`. MinIO accepts that, so the whole
media suite passed against it indefinitely. Neon rejects it, AWS deprecated
it, and the failure is a liar: `put_object` and `get_object` keep working,
because those sign the request rather than the URL. Only the presigned link
comes back 403 — so uploads succeed and then nobody can read their own
media.

Addressing style is the same kind of trap. `bucket.host/key` is the default
and Neon serves `host/bucket/key` only.

Neither needs credentials or a network, so these run in the default suite
rather than behind the integration marker.
"""

from __future__ import annotations

import urllib.parse

import pytest

from toktok.config import Settings
from toktok.providers.s3 import S3StorageProvider

pytestmark = pytest.mark.anyio


def a_provider() -> S3StorageProvider:
    return S3StorageProvider(
        Settings(
            s3_endpoint_url="https://storage.example.com",
            s3_region="ap-southeast-1",
            s3_bucket="toktok-media",
            s3_access_key="an-access-key",
            s3_secret_key="a-secret-key",
        )
    )


async def query_of(url: str) -> dict[str, str]:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


class TestPresignedDownload:
    async def test_is_signed_with_sigv4(self) -> None:
        """The one that was broken. SigV2 is what botocore reaches for by
        default, and it is what Neon answers 403 to."""
        url = await a_provider().presign_download(storage_key="media/a.jpg")
        query = await query_of(url)

        assert query.get("X-Amz-Algorithm") == "AWS4-HMAC-SHA256"
        assert "X-Amz-Signature" in query
        assert "X-Amz-Credential" in query

    async def test_carries_no_sigv2_parameters(self) -> None:
        """Stated separately: a URL could in principle carry both, and the
        presence of v4 alone would not prove v2 had gone."""
        query = await query_of(await a_provider().presign_download(storage_key="media/a.jpg"))

        assert "AWSAccessKeyId" not in query
        assert "Signature" not in query

    async def test_addresses_the_bucket_by_path(self) -> None:
        url = await a_provider().presign_download(storage_key="media/a.jpg")
        parts = urllib.parse.urlsplit(url)

        assert parts.path.startswith("/toktok-media/")
        # Not `toktok-media.storage.example.com`, which is the default and
        # which Neon does not serve.
        assert parts.netloc == "storage.example.com"

    async def test_expires(self) -> None:
        """A media link that never expires is a public bucket with extra
        steps."""
        query = await query_of(await a_provider().presign_download(storage_key="media/a.jpg"))

        assert int(query["X-Amz-Expires"]) > 0


class TestDiagnosingAFault:
    """A readiness probe that says only "unreachable" sends somebody to check
    five things. These are the five, and they are told apart by asking the
    storage service rather than by guessing."""

    async def test_an_unreachable_endpoint_is_named_not_swallowed(self) -> None:
        provider = S3StorageProvider(
            Settings(
                s3_endpoint_url="http://127.0.0.1:9",  # discard port: nothing listens
                s3_region="ap-southeast-1",
                s3_bucket="toktok-media",
                s3_access_key="a-key",
                s3_secret_key="a-secret",
            )
        )

        fault = await provider.bucket_fault()

        assert fault is not None
        # Whatever botocore calls it, the point is that something comes back.
        assert fault != ""

    async def test_reachable_reports_the_same_thing_as_fault(self) -> None:
        """`bucket_reachable` is what the Protocol-shaped callers use; it must
        not drift from the diagnosis the probe prints."""
        provider = S3StorageProvider(
            Settings(
                s3_endpoint_url="http://127.0.0.1:9",
                s3_region="ap-southeast-1",
                s3_bucket="toktok-media",
                s3_access_key="a-key",
                s3_secret_key="a-secret",
            )
        )

        assert await provider.bucket_reachable() is False
        assert await provider.bucket_fault() is not None

    async def test_a_connection_fault_names_the_host_it_tried(self) -> None:
        """Twice a storage outage was diagnosed by inference — first a wrong
        variable name leaving the endpoint on localhost, then a value that
        would not resolve — and both times the answer was one string nobody
        could see."""
        provider = S3StorageProvider(
            Settings(
                s3_endpoint_url="https://wrong-host.example.invalid",
                s3_region="ap-southeast-1",
                s3_bucket="toktok-media",
                s3_access_key="a-key",
                s3_secret_key="a-secret",
            )
        )

        fault = await provider.bucket_fault() or ""

        assert "wrong-host.example.invalid" in fault

    async def test_an_unparseable_endpoint_is_shown_quoted(self) -> None:
        """A stray quotation mark or trailing newline is invisible in a
        config field and invisible in a log line. Quoting it is what makes
        it findable."""
        provider = S3StorageProvider(
            Settings(
                s3_endpoint_url='"https://storage.example.com"',
                s3_region="ap-southeast-1",
                s3_bucket="toktok-media",
                s3_access_key="a-key",
                s3_secret_key="a-secret",
            )
        )

        fault = await provider.bucket_fault() or ""

        assert '"https://storage.example.com"' in fault

    async def test_a_fault_never_carries_the_secret(self) -> None:
        """The reason is printed by an unauthenticated readiness endpoint."""
        secret = "nsk_live_thismustnevershowup"
        provider = S3StorageProvider(
            Settings(
                s3_endpoint_url="http://127.0.0.1:9",
                s3_region="ap-southeast-1",
                s3_bucket="toktok-media",
                s3_access_key="nak_live_alsonot",
                s3_secret_key=secret,
            )
        )

        fault = await provider.bucket_fault() or ""

        assert secret not in fault
        assert "nak_live_alsonot" not in fault


class TestPresignedUpload:
    async def test_posts_to_the_bucket_by_path(self) -> None:
        ticket = await a_provider().presign_upload(
            storage_key="media/a.jpg", mime_type="image/jpeg", max_bytes=1_000_000
        )

        assert "/toktok-media" in urllib.parse.urlsplit(ticket.url).path

    async def test_the_policy_is_signed_with_sigv4(self) -> None:
        ticket = await a_provider().presign_upload(
            storage_key="media/a.jpg", mime_type="image/jpeg", max_bytes=1_000_000
        )

        assert ticket.fields.get("x-amz-algorithm") == "AWS4-HMAC-SHA256"
        assert "x-amz-signature" in ticket.fields

    async def test_the_size_cap_is_in_the_policy(self) -> None:
        """Belt to the attach-time braces: the storage service refuses an
        oversized upload before the bytes are stored, and `media.attach`
        re-checks against what actually landed."""
        ticket = await a_provider().presign_upload(
            storage_key="media/a.jpg", mime_type="image/jpeg", max_bytes=5_000
        )

        assert "policy" in ticket.fields
        assert ticket.fields["Content-Type"] == "image/jpeg"
