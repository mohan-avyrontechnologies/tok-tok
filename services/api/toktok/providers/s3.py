"""S3-compatible storage. MinIO locally, S3 or R2 in production.

Uploads are presigned POST policies rather than proxied bytes: a 40 MB PDF
goes client -> storage directly and never occupies an API worker.
"""

from __future__ import annotations

from typing import Any, cast

import aioboto3
from botocore.config import Config

from toktok.config import Settings
from toktok.providers.interfaces import PresignedUpload, StoredObject


class S3StorageProvider:
    name = "s3"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._session = aioboto3.Session()

    # Both of these are wrong by default against every provider except the
    # one this was developed on, and both fail in ways that look like a
    # permissions problem rather than a configuration one.
    #
    # **s3v4.** Without it, botocore presigns with SigV2 — `AWSAccessKeyId`,
    # `Signature`, `Expires` — which AWS deprecated and Neon rejects outright.
    # The give-away is subtle: `put_object` and `get_object` keep working,
    # because those are signed on the request rather than in the URL. Only
    # the presigned link comes back 403, so media uploads succeed and then
    # nobody can read them. MinIO accepts SigV2, which is why the whole test
    # suite passed against it for months.
    #
    # **Path addressing.** `bucket.host/key` is the default; Neon serves
    # `host/bucket/key` only. MinIO accepts both, AWS accepts both, R2
    # accepts both — so path style is the one choice that works everywhere.
    _CONFIG = Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
    )

    def _client(self) -> Any:
        return self._session.client(
            "s3",
            endpoint_url=self._settings.s3_endpoint_url,
            region_name=self._settings.s3_region,
            aws_access_key_id=self._settings.s3_access_key,
            aws_secret_access_key=self._settings.s3_secret_key,
            config=self._CONFIG,
        )

    async def presign_upload(
        self, *, storage_key: str, mime_type: str, max_bytes: int
    ) -> PresignedUpload:
        ttl = self._settings.s3_presign_ttl_seconds
        async with self._client() as client:
            post = await client.generate_presigned_post(
                Bucket=self._settings.s3_bucket,
                Key=storage_key,
                Fields={"Content-Type": mime_type},
                # The size cap is enforced by the storage service itself, so an
                # oversized upload is rejected before any bytes are stored.
                Conditions=[
                    {"Content-Type": mime_type},
                    ["content-length-range", 1, max_bytes],
                ],
                ExpiresIn=ttl,
            )
        return PresignedUpload(
            url=cast(str, post["url"]),
            fields=cast(dict[str, str], post["fields"]),
            storage_key=storage_key,
            expires_in=ttl,
        )

    async def presign_download(self, *, storage_key: str) -> str:
        async with self._client() as client:
            url = await client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._settings.s3_bucket, "Key": storage_key},
                ExpiresIn=self._settings.s3_presign_ttl_seconds,
            )
        return cast(str, url)

    async def head_object(self, *, storage_key: str) -> StoredObject | None:
        async with self._client() as client:
            try:
                response = await client.head_object(
                    Bucket=self._settings.s3_bucket, Key=storage_key
                )
            except Exception:
                # Any failure here means "we cannot confirm this object", which
                # must be treated as absent rather than assumed fine.
                return None
        return StoredObject(
            storage_key=storage_key,
            size_bytes=int(response.get("ContentLength", 0)),
            mime_type=str(response.get("ContentType") or "application/octet-stream"),
        )

    async def get_object(self, *, storage_key: str) -> bytes:
        async with self._client() as client:
            response = await client.get_object(Bucket=self._settings.s3_bucket, Key=storage_key)
            body = await response["Body"].read()
        return cast(bytes, body)

    async def put_object(self, *, storage_key: str, data: bytes, mime_type: str) -> None:
        async with self._client() as client:
            await client.put_object(
                Bucket=self._settings.s3_bucket,
                Key=storage_key,
                Body=data,
                ContentType=mime_type,
            )

    async def delete_object(self, *, storage_key: str) -> None:
        async with self._client() as client:
            await client.delete_object(Bucket=self._settings.s3_bucket, Key=storage_key)

    async def bucket_reachable(self) -> bool:
        """Used by the readiness probe."""
        try:
            async with self._client() as client:
                await client.head_bucket(Bucket=self._settings.s3_bucket)
        except Exception:
            return False
        return True
