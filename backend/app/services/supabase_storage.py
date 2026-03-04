"""
Supabase Storage Service

Handles file uploads and downloads for session recordings.

Storage Structure:
    session-recordings/
    ├── growth/                     # Growth engine recordings (multi-worker)
    │   ├── {task_id}/
    │   │   ├── video.webm          # Screen recording
    │   │   └── trace.zip           # Playwright trace
    │   └── ...
    └── {task_id}.webm              # Research/verification recordings (single-worker)

Usage:
    from app.services.supabase_storage import supabase_storage_service

    # Single-worker mode (research/verification)
    url = await supabase_storage_service.upload_recording(task_id, file_data)
    await supabase_storage_service.delete_recording(task_id)
    
    # Multi-worker mode (growth)
    urls = await supabase_storage_service.upload_growth_recording(task_id, video_data, trace_data)
    await supabase_storage_service.delete_growth_recording(task_id)
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Retry configuration
MAX_RETRIES = 3
RETRY_DELAYS = [1, 2, 4]  # Exponential backoff in seconds

# Bucket name for session recordings
RECORDINGS_BUCKET = "session-recordings"

# Growth recordings folder prefix
GROWTH_FOLDER = "growth"


@dataclass
class GrowthRecordingInfo:
    """Information about a growth recording."""
    task_id: str
    video_url: str | None
    trace_url: str | None
    video_size_bytes: int
    trace_size_bytes: int
    created_at: datetime


class SupabaseStorageService:
    """
    Handles Supabase Storage operations for session recordings.

    Uses Supabase Storage REST API with service role key for server-side uploads.
    """

    def __init__(self):
        self._base_url = settings.SUPABASE_URL
        self._service_key = settings.SUPABASE_SERVICE_ROLE_KEY

    @property
    def _storage_url(self) -> str:
        """Get the Supabase Storage API URL."""
        return f"{self._base_url}/storage/v1"

    @property
    def _headers(self) -> dict[str, str]:
        """Get authorization headers using service role key."""
        return {
            "Authorization": f"Bearer {self._service_key}",
            "apikey": self._service_key,
        }

    async def ensure_bucket_exists(self) -> bool:
        """
        Ensure the recordings bucket exists, create if not.

        Returns:
            True if bucket exists or was created successfully.
        """
        try:
            async with httpx.AsyncClient() as client:
                # Check if bucket exists
                response = await client.get(
                    f"{self._storage_url}/bucket/{RECORDINGS_BUCKET}",
                    headers=self._headers,
                )

                if response.status_code == 200:
                    logger.debug(f"Bucket '{RECORDINGS_BUCKET}' already exists")
                    return True

                if response.status_code in (400, 404):
                    # Create bucket with minimal config (Supabase free tier restrictions)
                    create_response = await client.post(
                        f"{self._storage_url}/bucket",
                        headers=self._headers,
                        json={
                            "id": RECORDINGS_BUCKET,
                            "name": RECORDINGS_BUCKET,
                            "public": True,  # Public read access for playback
                        },
                    )

                    if create_response.status_code in (200, 201):
                        logger.info(f"Created bucket '{RECORDINGS_BUCKET}'")
                        return True

                    logger.error(f"Failed to create bucket: {create_response.text}")
                    return False

                logger.error(f"Unexpected response checking bucket: {response.status_code}")
                return False

        except Exception as e:
            logger.exception(f"Error ensuring bucket exists: {e}")
            return False

    async def upload_recording(
        self,
        task_id: str,
        file_data: bytes,
        content_type: str = "video/webm",
        attempt_count: int | None = None,
    ) -> str | None:
        """
        Upload a session recording to Supabase Storage with retry logic.

        Args:
            task_id: Task ID used as filename
            file_data: Video file bytes
            content_type: MIME type of the file
            attempt_count: Task attempt number (1-indexed) to prevent overwrites

        Returns:
            Public URL of the uploaded file, or None on failure.
        """
        if not file_data:
            logger.warning("No file data provided for upload")
            return None

        # Ensure bucket exists (do this once before retries)
        if not await self.ensure_bucket_exists():
            logger.error("Cannot upload: bucket does not exist")
            return None

        # Include attempt_count in filename to prevent overwrites across attempts
        if attempt_count and attempt_count > 1:
            file_path = f"{task_id}_a{attempt_count}.webm"
        else:
            file_path = f"{task_id}.webm"
        upload_url = f"{self._storage_url}/object/{RECORDINGS_BUCKET}/{file_path}"
        file_size_mb = len(file_data) / (1024 * 1024)
        last_error = None

        logger.info(f"Uploading recording for task {task_id} ({file_size_mb:.2f} MB)")

        for attempt in range(MAX_RETRIES):
            try:
                async with httpx.AsyncClient() as client:
                    response = await client.post(
                        upload_url,
                        headers={
                            **self._headers,
                            "Content-Type": content_type,
                            "x-upsert": "true",  # Overwrite if exists
                        },
                        content=file_data,
                        timeout=300.0,  # 5 minute timeout for large files
                    )

                    if response.status_code in (200, 201):
                        public_url = f"{self._base_url}/storage/v1/object/public/{RECORDINGS_BUCKET}/{file_path}"
                        logger.info(f"Successfully uploaded recording for task {task_id}: {public_url}")
                        return public_url

                    logger.warning(
                        f"Failed to upload recording for task {task_id}: "
                        f"status={response.status_code} (attempt {attempt + 1}/{MAX_RETRIES}) - {response.text[:200]}"
                    )
                    last_error = f"HTTP {response.status_code}: {response.text[:100]}"

            except httpx.TimeoutException as e:
                logger.warning(f"Timeout uploading recording for task {task_id} (attempt {attempt + 1}/{MAX_RETRIES})")
                last_error = str(e)
            except Exception as e:
                logger.warning(f"Error uploading recording for task {task_id} (attempt {attempt + 1}/{MAX_RETRIES}): {e}")
                last_error = str(e)

            # Wait before retry (except on last attempt)
            if attempt < MAX_RETRIES - 1:
                delay = RETRY_DELAYS[attempt]
                logger.info(f"Retrying upload in {delay}s...")
                await asyncio.sleep(delay)

        logger.error(f"Failed to upload recording for task {task_id} after {MAX_RETRIES} attempts: {last_error}")
        return None

    async def upload_generic(
        self,
        file_name: str,
        file_data: bytes,
        content_type: str = "application/octet-stream",
        folder_prefix: str = "uploads",
    ) -> str | None:
        """
        Upload arbitrary file data to Supabase Storage.

        Args:
            file_name: Name of the file
            file_data: File bytes
            content_type: MIME type
            folder_prefix: Folder prefix within the bucket

        Returns:
            Public URL or None on failure.
        """
        if not file_data:
            logger.warning("No file data provided for upload")
            return None

        if not await self.ensure_bucket_exists():
            logger.error("Cannot upload: bucket does not exist")
            return None

        sanitized = file_name or "file"
        file_path = f"{folder_prefix}/{sanitized}"
        upload_url = f"{self._storage_url}/object/{RECORDINGS_BUCKET}/{file_path}"

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    upload_url,
                    headers={
                        **self._headers,
                        "Content-Type": content_type,
                        "x-upsert": "true",
                    },
                    content=file_data,
                    timeout=120.0,
                )
            if response.status_code in (200, 201):
                return f"{self._base_url}/storage/v1/object/public/{RECORDINGS_BUCKET}/{file_path}"
            logger.error(f"Failed to upload file: {response.status_code} {response.text[:200]}")
        except Exception as e:
            logger.exception(f"Error uploading file: {e}")
        return None

    async def create_signed_url(
        self,
        *,
        bucket: str,
        key: str,
        expires_in_seconds: int = 300,
        download: bool | None = None,
    ) -> str | None:
        """
        Create a signed URL for a private object.

        Args:
            bucket: Storage bucket name.
            key: Object key/path within the bucket.
            expires_in_seconds: Signed URL TTL in seconds.
            download: Whether to request download disposition for the signed URL.

        Returns:
            Signed URL, or None on failure.
        """
        bucket_name = (bucket or "").strip()
        object_key = (key or "").strip().lstrip("/")
        if not bucket_name or not object_key:
            logger.warning("Cannot sign URL without bucket + key")
            return None

        ttl = max(60, min(int(expires_in_seconds or 300), 3600))
        encoded_key = quote(object_key, safe="/")
        sign_url = f"{self._storage_url}/object/sign/{bucket_name}/{encoded_key}"

        try:
            payload: dict[str, object] = {"expiresIn": ttl}
            if isinstance(download, bool):
                payload["download"] = download
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    sign_url,
                    headers={**self._headers, "Content-Type": "application/json"},
                    json=payload,
                    timeout=30.0,
                )

            if response.status_code not in (200, 201):
                logger.error(
                    "Failed to create signed URL for %s/%s: %s %s",
                    bucket_name,
                    object_key,
                    response.status_code,
                    response.text[:200],
                )
                return None

            payload = response.json() if response.content else {}
            signed = str(
                payload.get("signedURL")
                or payload.get("signedUrl")
                or payload.get("signed_url")
                or ""
            ).strip()
            if not signed:
                logger.error("Signed URL response missing signedURL for %s/%s", bucket_name, object_key)
                return None

            if signed.startswith(("http://", "https://")):
                return signed
            if signed.startswith("/storage/v1/"):
                return f"{self._base_url}{signed}"
            if signed.startswith("/"):
                return f"{self._storage_url}{signed}"
            return f"{self._storage_url}/{signed}"
        except Exception as e:
            logger.exception("Error creating signed URL for %s/%s: %s", bucket_name, object_key, e)
            return None

    def build_public_object_url(self, *, bucket: str, key: str) -> str | None:
        """
        Build a public URL for an object path.

        Returns:
            Public object URL, or None if bucket/key is invalid.
        """
        bucket_name = (bucket or "").strip()
        object_key = (key or "").strip().lstrip("/")
        if not bucket_name or not object_key:
            return None
        encoded_key = quote(object_key, safe="/")
        return f"{self._base_url}/storage/v1/object/public/{bucket_name}/{encoded_key}"

    async def delete_object(self, *, bucket: str, key: str) -> bool:
        """
        Delete a single object from Supabase Storage.

        Returns:
            True if deleted or already missing.
        """
        bucket_name = (bucket or "").strip()
        object_key = (key or "").strip().lstrip("/")
        if not bucket_name or not object_key:
            logger.warning("Cannot delete object without bucket + key")
            return False

        # Supabase Storage remove API is more stable when deleting via prefixes payload.
        # It returns HTTP 200 with [] even when the object is already missing.
        delete_url = f"{self._storage_url}/object/{bucket_name}"

        try:
            async with httpx.AsyncClient() as client:
                response = await client.request(
                    "DELETE",
                    delete_url,
                    headers={**self._headers, "Content-Type": "application/json"},
                    json={"prefixes": [object_key]},
                )
            if response.status_code in (200, 204):
                return True
            # Some deployments respond with HTTP 400 + not_found payload for missing objects.
            body = str(response.text or "")[:500].lower()
            if response.status_code == 400 and ("not_found" in body or "object not found" in body):
                return True
            logger.error(
                "Failed to delete storage object %s/%s: %s %s",
                bucket_name,
                object_key,
                response.status_code,
                response.text[:200],
            )
            return False
        except Exception as e:
            logger.exception("Error deleting storage object %s/%s: %s", bucket_name, object_key, e)
            return False

    async def delete_prefix(self, *, bucket: str, prefix: str, limit: int = 1000) -> int:
        """
        Delete all objects under a storage prefix.

        Returns:
            Number of objects deleted.
        """
        bucket_name = (bucket or "").strip()
        normalized_prefix = (prefix or "").strip().lstrip("/")
        if normalized_prefix and not normalized_prefix.endswith("/"):
            normalized_prefix = f"{normalized_prefix}/"
        if not bucket_name or not normalized_prefix:
            return 0

        list_url = f"{self._storage_url}/object/list/{bucket_name}"
        page_size = max(1, min(int(limit or 1000), 1000))
        offset = 0
        keys: list[str] = []

        try:
            async with httpx.AsyncClient() as client:
                while True:
                    response = await client.post(
                        list_url,
                        headers=self._headers,
                        json={
                            "prefix": normalized_prefix,
                            "limit": page_size,
                            "offset": offset,
                            "sortBy": {"column": "name", "order": "asc"},
                        },
                        timeout=30.0,
                    )
                    if response.status_code != 200:
                        logger.warning(
                            "Failed to list prefix %s in %s: %s %s",
                            normalized_prefix,
                            bucket_name,
                            response.status_code,
                            response.text[:200],
                        )
                        break

                    rows = response.json()
                    if not isinstance(rows, list) or not rows:
                        break

                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        name = str(row.get("name") or "").strip().lstrip("/")
                        if not name:
                            continue
                        if not name.startswith(normalized_prefix):
                            name = f"{normalized_prefix}{name}"
                        if name.endswith("/"):
                            continue
                        keys.append(name)

                    if len(rows) < page_size:
                        break
                    offset += page_size

        except Exception as e:
            logger.warning(
                "Error listing prefix %s in %s for deletion: %s",
                normalized_prefix,
                bucket_name,
                e,
            )
            return 0

        deleted = 0
        for key in keys:
            if await self.delete_object(bucket=bucket_name, key=key):
                deleted += 1
        if deleted:
            logger.info(
                "Deleted %s object(s) under prefix %s in bucket %s",
                deleted,
                normalized_prefix,
                bucket_name,
            )
        return deleted

    async def download_recording_from_browser_service(
        self,
        task_id: str,
        browser_service_url: str,
    ) -> bytes | None:
        """
        Download a recording from the browser-service container with retry logic.

        Args:
            task_id: Task ID of the recording
            browser_service_url: Base URL of browser-service

        Returns:
            Recording file bytes, or None if not found.
        """
        download_url = f"{browser_service_url.rstrip('/')}/recordings/{task_id}"
        last_error = None

        for attempt in range(MAX_RETRIES):
            try:
                async with httpx.AsyncClient() as client:
                    response = await client.get(
                        download_url,
                        timeout=120.0,  # 2 minute timeout for download
                    )

                    if response.status_code == 200:
                        logger.info(f"Downloaded recording for task {task_id} ({len(response.content)} bytes)")
                        return response.content

                    if response.status_code == 404:
                        logger.warning(f"Recording not found for task {task_id} (attempt {attempt + 1}/{MAX_RETRIES})")
                        # Try growth-style recording path (multi-worker mode)
                        growth_url = f"{browser_service_url.rstrip('/')}/recordings/growth/{task_id}/video"
                        growth_response = await client.get(growth_url, timeout=120.0)
                        if growth_response.status_code == 200:
                            logger.info(
                                f"Downloaded growth recording for task {task_id} ({len(growth_response.content)} bytes)"
                            )
                            return growth_response.content
                        return None

                    logger.warning(
                        f"Failed to download recording for task {task_id}: "
                        f"status={response.status_code} (attempt {attempt + 1}/{MAX_RETRIES})"
                    )
                    last_error = f"HTTP {response.status_code}"

            except httpx.TimeoutException as e:
                logger.warning(f"Timeout downloading recording for task {task_id} (attempt {attempt + 1}/{MAX_RETRIES})")
                last_error = str(e)
            except Exception as e:
                logger.warning(f"Error downloading recording for task {task_id} (attempt {attempt + 1}/{MAX_RETRIES}): {e}")
                last_error = str(e)

            # Wait before retry (except on last attempt)
            if attempt < MAX_RETRIES - 1:
                delay = RETRY_DELAYS[attempt]
                logger.info(f"Retrying download in {delay}s...")
                await asyncio.sleep(delay)

        logger.error(f"Failed to download recording for task {task_id} after {MAX_RETRIES} attempts: {last_error}")
        return None

    async def delete_recording(self, task_id: str) -> bool:
        """
        Delete a session recording from Supabase Storage.

        Args:
            task_id: Task ID of the recording to delete

        Returns:
            True if deleted successfully (or didn't exist).
        """
        try:
            file_path = f"{task_id}.webm"
            delete_url = f"{self._storage_url}/object/{RECORDINGS_BUCKET}/{file_path}"

            async with httpx.AsyncClient() as client:
                response = await client.delete(
                    delete_url,
                    headers=self._headers,
                )

                if response.status_code in (200, 204, 404):
                    # 404 is OK - file may not exist
                    logger.info(f"Deleted recording for task {task_id}")
                    return True

                logger.error(f"Failed to delete recording: {response.status_code} - {response.text}")
                return False

        except Exception as e:
            logger.exception(f"Error deleting recording for task {task_id}: {e}")
            return False

    async def delete_recording_from_browser_service(
        self,
        task_id: str,
        browser_service_url: str,
    ) -> bool:
        """
        Delete a recording from the browser-service container.

        Called after successful upload to Supabase to free container disk space.

        Args:
            task_id: Task ID of the recording
            browser_service_url: Base URL of browser-service

        Returns:
            True if deleted successfully.
        """
        try:
            delete_url = f"{browser_service_url.rstrip('/')}/recordings/{task_id}"

            async with httpx.AsyncClient() as client:
                response = await client.delete(delete_url)

                if response.status_code in (200, 204):
                    logger.debug(f"Deleted recording from browser-service for task {task_id}")
                    return True

                if response.status_code == 404:
                    growth_delete_url = f"{browser_service_url.rstrip('/')}/recordings/growth/{task_id}"
                    growth_response = await client.delete(growth_delete_url)
                    if growth_response.status_code in (200, 204, 404):
                        logger.debug(f"Deleted growth recording for task {task_id}")
                        return True

                logger.warning(f"Failed to delete from browser-service: {response.status_code}")
                return False

        except Exception as e:
            logger.warning(f"Error deleting recording from browser-service: {e}")
            return False

    async def get_recording_url(self, task_id: str) -> str | None:
        """
        Get the public URL for a recording.

        Args:
            task_id: Task ID of the recording

        Returns:
            Public URL or None if not found.
        """
        try:
            file_path = f"{task_id}.webm"
            check_url = f"{self._storage_url}/object/info/public/{RECORDINGS_BUCKET}/{file_path}"

            async with httpx.AsyncClient() as client:
                response = await client.head(
                    f"{self._base_url}/storage/v1/object/public/{RECORDINGS_BUCKET}/{file_path}"
                )

                if response.status_code == 200:
                    return f"{self._base_url}/storage/v1/object/public/{RECORDINGS_BUCKET}/{file_path}"

                return None

        except Exception as e:
            logger.warning(f"Error checking recording URL: {e}")
            return None

    # =========================================================================
    # GROWTH RECORDINGS (Multi-worker mode)
    # =========================================================================

    async def upload_growth_recording(
        self,
        task_id: str,
        video_data: bytes | None = None,
        trace_data: bytes | None = None,
    ) -> dict[str, str | None]:
        """
        Upload growth recording files (video and/or trace) to Supabase Storage.

        Files are stored in: growth/{task_id}/video.webm, growth/{task_id}/trace.zip

        Args:
            task_id: Task ID used as folder name
            video_data: Video file bytes (WebM)
            trace_data: Playwright trace file bytes (ZIP)

        Returns:
            {"video_url": "...", "trace_url": "..."} with public URLs or None for missing files.
        """
        if not video_data and not trace_data:
            logger.warning("No file data provided for growth recording upload")
            return {"video_url": None, "trace_url": None}

        # Ensure bucket exists
        if not await self.ensure_bucket_exists():
            logger.error("Cannot upload: bucket does not exist")
            return {"video_url": None, "trace_url": None}

        result = {"video_url": None, "trace_url": None}

        # Upload video
        if video_data:
            video_path = f"{GROWTH_FOLDER}/{task_id}/video.webm"
            video_url = await self._upload_file(
                video_path, video_data, "video/webm"
            )
            result["video_url"] = video_url

        # Upload trace
        if trace_data:
            trace_path = f"{GROWTH_FOLDER}/{task_id}/trace.zip"
            trace_url = await self._upload_file(
                trace_path, trace_data, "application/zip"
            )
            result["trace_url"] = trace_url

        return result

    async def _upload_file(
        self,
        file_path: str,
        file_data: bytes,
        content_type: str,
    ) -> str | None:
        """
        Upload a single file to Supabase Storage with retry logic.

        Args:
            file_path: Path within the bucket
            file_data: File bytes
            content_type: MIME type

        Returns:
            Public URL or None on failure.
        """
        upload_url = f"{self._storage_url}/object/{RECORDINGS_BUCKET}/{file_path}"
        file_size_mb = len(file_data) / (1024 * 1024)
        last_error = None

        logger.info(f"Uploading {file_path} ({file_size_mb:.2f} MB)")

        for attempt in range(MAX_RETRIES):
            try:
                async with httpx.AsyncClient() as client:
                    response = await client.post(
                        upload_url,
                        headers={
                            **self._headers,
                            "Content-Type": content_type,
                            "x-upsert": "true",  # Overwrite if exists
                        },
                        content=file_data,
                        timeout=300.0,  # 5 minute timeout for large files
                    )

                    if response.status_code in (200, 201):
                        public_url = f"{self._base_url}/storage/v1/object/public/{RECORDINGS_BUCKET}/{file_path}"
                        logger.info(f"Successfully uploaded {file_path}: {public_url}")
                        return public_url

                    logger.warning(
                        f"Failed to upload {file_path}: "
                        f"status={response.status_code} (attempt {attempt + 1}/{MAX_RETRIES}) - {response.text[:200]}"
                    )
                    last_error = f"HTTP {response.status_code}: {response.text[:100]}"

            except httpx.TimeoutException as e:
                logger.warning(f"Timeout uploading {file_path} (attempt {attempt + 1}/{MAX_RETRIES})")
                last_error = str(e)
            except Exception as e:
                logger.warning(f"Error uploading {file_path} (attempt {attempt + 1}/{MAX_RETRIES}): {e}")
                last_error = str(e)

            # Wait before retry (except on last attempt)
            if attempt < MAX_RETRIES - 1:
                delay = RETRY_DELAYS[attempt]
                logger.info(f"Retrying upload in {delay}s...")
                await asyncio.sleep(delay)

        logger.error(f"Failed to upload {file_path} after {MAX_RETRIES} attempts: {last_error}")
        return None

    async def download_growth_recording(
        self,
        task_id: str,
        browser_service_url: str,
    ) -> dict[str, bytes | None]:
        """
        Download growth recording files (video and trace) from browser-service.

        Args:
            task_id: Task ID
            browser_service_url: Base URL of browser-service

        Returns:
            {"video": bytes | None, "trace": bytes | None}
        """
        result = {"video": None, "trace": None}

        # Download video
        video_url = f"{browser_service_url.rstrip('/')}/recordings/growth/{task_id}/video"
        video_data = await self._download_file(video_url)
        if video_data:
            result["video"] = video_data

        # Download trace
        trace_url = f"{browser_service_url.rstrip('/')}/recordings/growth/{task_id}/trace"
        trace_data = await self._download_file(trace_url)
        if trace_data:
            result["trace"] = trace_data

        return result

    async def _download_file(self, url: str) -> bytes | None:
        """Download a file from a URL with retry logic."""
        last_error = None

        for attempt in range(MAX_RETRIES):
            try:
                async with httpx.AsyncClient() as client:
                    response = await client.get(url, timeout=120.0)

                    if response.status_code == 200:
                        logger.info(f"Downloaded {url} ({len(response.content)} bytes)")
                        return response.content

                    if response.status_code == 404:
                        logger.debug(f"File not found: {url}")
                        return None

                    logger.warning(
                        f"Failed to download {url}: status={response.status_code} "
                        f"(attempt {attempt + 1}/{MAX_RETRIES})"
                    )
                    last_error = f"HTTP {response.status_code}"

            except httpx.TimeoutException as e:
                logger.warning(f"Timeout downloading {url} (attempt {attempt + 1}/{MAX_RETRIES})")
                last_error = str(e)
            except Exception as e:
                logger.warning(f"Error downloading {url} (attempt {attempt + 1}/{MAX_RETRIES}): {e}")
                last_error = str(e)

            if attempt < MAX_RETRIES - 1:
                delay = RETRY_DELAYS[attempt]
                await asyncio.sleep(delay)

        logger.error(f"Failed to download {url} after {MAX_RETRIES} attempts: {last_error}")
        return None

    async def delete_growth_recording(self, task_id: str) -> bool:
        """
        Delete a growth recording folder (video + trace) from Supabase Storage.

        Args:
            task_id: Task ID

        Returns:
            True if deleted successfully.
        """
        try:
            # Delete both video and trace
            video_path = f"{GROWTH_FOLDER}/{task_id}/video.webm"
            trace_path = f"{GROWTH_FOLDER}/{task_id}/trace.zip"

            async with httpx.AsyncClient() as client:
                # Delete video
                video_response = await client.delete(
                    f"{self._storage_url}/object/{RECORDINGS_BUCKET}/{video_path}",
                    headers=self._headers,
                )
                
                # Delete trace
                trace_response = await client.delete(
                    f"{self._storage_url}/object/{RECORDINGS_BUCKET}/{trace_path}",
                    headers=self._headers,
                )

                # Consider success if either file was deleted or didn't exist
                success = (
                    video_response.status_code in (200, 204, 404) and
                    trace_response.status_code in (200, 204, 404)
                )

                if success:
                    logger.info(f"Deleted growth recording for task {task_id}")
                else:
                    logger.warning(
                        f"Partial deletion for task {task_id}: "
                        f"video={video_response.status_code}, trace={trace_response.status_code}"
                    )

                return success

        except Exception as e:
            logger.exception(f"Error deleting growth recording for task {task_id}: {e}")
            return False

    async def delete_growth_recording_from_browser_service(
        self,
        task_id: str,
        browser_service_url: str,
    ) -> bool:
        """
        Delete a growth recording from the browser-service container.

        Args:
            task_id: Task ID
            browser_service_url: Base URL of browser-service

        Returns:
            True if deleted successfully.
        """
        try:
            delete_url = f"{browser_service_url.rstrip('/')}/recordings/growth/{task_id}"

            async with httpx.AsyncClient() as client:
                response = await client.delete(delete_url)

                if response.status_code in (200, 204):
                    logger.debug(f"Deleted growth recording from browser-service for task {task_id}")
                    return True

                logger.warning(f"Failed to delete from browser-service: {response.status_code}")
                return False

        except Exception as e:
            logger.warning(f"Error deleting growth recording from browser-service: {e}")
            return False

    async def list_growth_recordings(self) -> list[GrowthRecordingInfo]:
        """
        List all growth recordings in Supabase Storage.

        Returns:
            List of GrowthRecordingInfo objects.
        """
        try:
            # List all objects in the growth folder
            list_url = f"{self._storage_url}/object/list/{RECORDINGS_BUCKET}"
            
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    list_url,
                    headers=self._headers,
                    json={"prefix": f"{GROWTH_FOLDER}/", "limit": 1000},
                )

                if response.status_code != 200:
                    logger.warning(f"Failed to list growth recordings: {response.status_code}")
                    return []

                files = response.json()
                
                # Group files by task_id
                task_files: dict[str, dict[str, Any]] = {}
                
                for file_info in files:
                    name = file_info.get("name", "")
                    # Format: growth/{task_id}/video.webm or growth/{task_id}/trace.zip
                    parts = name.split("/")
                    if len(parts) >= 3:
                        task_id = parts[1]
                        filename = parts[2]
                        
                        if task_id not in task_files:
                            task_files[task_id] = {
                                "task_id": task_id,
                                "video_url": None,
                                "trace_url": None,
                                "video_size": 0,
                                "trace_size": 0,
                                "created_at": file_info.get("created_at"),
                            }
                        
                        size = file_info.get("metadata", {}).get("size", 0)
                        
                        if filename == "video.webm":
                            task_files[task_id]["video_url"] = (
                                f"{self._base_url}/storage/v1/object/public/"
                                f"{RECORDINGS_BUCKET}/{name}"
                            )
                            task_files[task_id]["video_size"] = size
                        elif filename == "trace.zip":
                            task_files[task_id]["trace_url"] = (
                                f"{self._base_url}/storage/v1/object/public/"
                                f"{RECORDINGS_BUCKET}/{name}"
                            )
                            task_files[task_id]["trace_size"] = size

                # Convert to GrowthRecordingInfo objects
                recordings = []
                for task_data in task_files.values():
                    created_at = task_data.get("created_at")
                    if created_at:
                        try:
                            created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                        except Exception:
                            created_at = datetime.now(timezone.utc)
                    else:
                        created_at = datetime.now(timezone.utc)

                    recordings.append(GrowthRecordingInfo(
                        task_id=task_data["task_id"],
                        video_url=task_data["video_url"],
                        trace_url=task_data["trace_url"],
                        video_size_bytes=task_data["video_size"],
                        trace_size_bytes=task_data["trace_size"],
                        created_at=created_at,
                    ))

                # Sort by created_at descending
                recordings.sort(key=lambda r: r.created_at, reverse=True)
                
                return recordings

        except Exception as e:
            logger.exception(f"Error listing growth recordings: {e}")
            return []

    async def get_growth_recording_urls(self, task_id: str) -> dict[str, str | None]:
        """
        Get public URLs for a growth recording.

        Args:
            task_id: Task ID

        Returns:
            {"video_url": "..." | None, "trace_url": "..." | None}
        """
        video_path = f"{GROWTH_FOLDER}/{task_id}/video.webm"
        trace_path = f"{GROWTH_FOLDER}/{task_id}/trace.zip"

        result = {"video_url": None, "trace_url": None}

        try:
            async with httpx.AsyncClient() as client:
                # Check video
                video_check_url = f"{self._base_url}/storage/v1/object/public/{RECORDINGS_BUCKET}/{video_path}"
                video_response = await client.head(video_check_url)
                if video_response.status_code == 200:
                    result["video_url"] = video_check_url

                # Check trace
                trace_check_url = f"{self._base_url}/storage/v1/object/public/{RECORDINGS_BUCKET}/{trace_path}"
                trace_response = await client.head(trace_check_url)
                if trace_response.status_code == 200:
                    result["trace_url"] = trace_check_url

        except Exception as e:
            logger.warning(f"Error checking growth recording URLs: {e}")

        return result

    # =========================================================================
    # SCREENSHOTS (Lightpanda/Chrome Headless Mode)
    # =========================================================================

    async def upload_screenshot(
        self,
        task_id: str,
        step_number: int,
        screenshot_data: bytes,
        attempt_count: int = 1,
        executor_type: str = "lightpanda",
    ) -> str | None:
        """
        Upload a step screenshot to Supabase Storage.

        Screenshots are stored in: screenshots/{task_id}/attempt_{attempt_count}/step_{step_number:03d}.png

        Args:
            task_id: Task ID
            step_number: Step number within the flow
            screenshot_data: PNG image bytes
            attempt_count: Task attempt number (1-indexed)
            executor_type: Browser used (lightpanda, chrome_headless, etc.)

        Returns:
            Public URL of the uploaded screenshot, or None on failure.
        """
        if not screenshot_data:
            logger.warning(f"No screenshot data provided for task {task_id}, step {step_number}")
            return None

        # Ensure bucket exists
        if not await self.ensure_bucket_exists():
            logger.error("Cannot upload: bucket does not exist")
            return None

        # Build path: screenshots/{task_id}/attempt_{n}/step_{xxx}.png
        folder_path = f"screenshots/{task_id}/attempt_{attempt_count}"
        file_name = f"step_{step_number:03d}.png"
        file_path = f"{folder_path}/{file_name}"
        upload_url = f"{self._storage_url}/object/{RECORDINGS_BUCKET}/{file_path}"
        file_size_kb = len(screenshot_data) / 1024

        logger.info(f"Uploading screenshot for task {task_id}, step {step_number} ({file_size_kb:.1f} KB, {executor_type})")

        for attempt in range(MAX_RETRIES):
            try:
                async with httpx.AsyncClient() as client:
                    response = await client.post(
                        upload_url,
                        headers={
                            **self._headers,
                            "Content-Type": "image/png",
                            "x-upsert": "true",
                        },
                        content=screenshot_data,
                        timeout=60.0,  # 1 minute timeout for screenshots
                    )

                    if response.status_code in (200, 201):
                        public_url = f"{self._base_url}/storage/v1/object/public/{RECORDINGS_BUCKET}/{file_path}"
                        logger.debug(f"Successfully uploaded screenshot: {public_url}")
                        return public_url

                    logger.warning(
                        f"Failed to upload screenshot for task {task_id}, step {step_number}: "
                        f"status={response.status_code} (attempt {attempt + 1}/{MAX_RETRIES})"
                    )

            except httpx.TimeoutException:
                logger.warning(f"Timeout uploading screenshot (attempt {attempt + 1}/{MAX_RETRIES})")
            except Exception as e:
                logger.warning(f"Error uploading screenshot (attempt {attempt + 1}/{MAX_RETRIES}): {e}")

            # Wait before retry
            if attempt < MAX_RETRIES - 1:
                delay = RETRY_DELAYS[attempt]
                await asyncio.sleep(delay)

        logger.error(f"Failed to upload screenshot for task {task_id}, step {step_number} after {MAX_RETRIES} attempts")
        return None

    async def upload_screenshots_batch(
        self,
        task_id: str,
        screenshots: list[dict],
        attempt_count: int = 1,
        executor_type: str = "lightpanda",
    ) -> list[str]:
        """
        Upload multiple screenshots in batch.

        Args:
            task_id: Task ID
            screenshots: List of {"step_number": int, "data": bytes}
            attempt_count: Task attempt number
            executor_type: Browser executor type

        Returns:
            List of public URLs (None for failed uploads)
        """
        urls = []
        for screenshot in screenshots:
            url = await self.upload_screenshot(
                task_id=task_id,
                step_number=screenshot["step_number"],
                screenshot_data=screenshot["data"],
                attempt_count=attempt_count,
                executor_type=executor_type,
            )
            urls.append(url)
        return urls

    async def delete_screenshots(self, task_id: str) -> bool:
        """
        Delete all screenshots for a task.

        Args:
            task_id: Task ID

        Returns:
            True if deleted successfully (or didn't exist)
        """
        try:
            folder_path = f"screenshots/{task_id}"
            delete_url = f"{self._storage_url}/object/{RECORDINGS_BUCKET}"

            async with httpx.AsyncClient() as client:
                response = await client.delete(
                    delete_url,
                    headers=self._headers,
                    params={"prefix": folder_path},
                )

                if response.status_code in (200, 204, 404):
                    logger.info(f"Deleted screenshots for task {task_id}")
                    return True

                logger.error(f"Failed to delete screenshots: {response.status_code}")
                return False

        except Exception as e:
            logger.exception(f"Error deleting screenshots for task {task_id}: {e}")
            return False

    async def get_screenshot_urls(self, task_id: str, attempt_count: int = 1) -> list[str]:
        """
        Get all screenshot URLs for a task attempt.

        Args:
            task_id: Task ID
            attempt_count: Attempt number

        Returns:
            List of public URLs for all screenshots
        """
        folder_path = f"screenshots/{task_id}/attempt_{attempt_count}"
        list_url = f"{self._storage_url}/object/list/{RECORDINGS_BUCKET}"

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    list_url,
                    headers=self._headers,
                    json={
                        "prefix": folder_path,
                        "limit": 100,
                    },
                )

                if response.status_code != 200:
                    return []

                data = response.json()
                urls = []
                for item in data.get("items", []):
                    if item["name"].endswith(".png"):
                        url = f"{self._base_url}/storage/v1/object/public/{RECORDINGS_BUCKET}/{item['name']}"
                        urls.append(url)

                return sorted(urls)  # Sort by step number

        except Exception as e:
            logger.warning(f"Error listing screenshots for task {task_id}: {e}")
            return []


# Singleton instance
supabase_storage_service = SupabaseStorageService()
