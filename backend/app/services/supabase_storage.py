"""
Supabase Storage Service

Handles file uploads and downloads for session recordings.

Usage:
    from app.services.supabase_storage import supabase_storage_service

    url = await supabase_storage_service.upload_recording(task_id, file_data)
    await supabase_storage_service.delete_recording(task_id)
"""

import asyncio
import logging
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Retry configuration
MAX_RETRIES = 3
RETRY_DELAYS = [1, 2, 4]  # Exponential backoff in seconds

# Bucket name for session recordings
RECORDINGS_BUCKET = "session-recordings"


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
                        # Don't retry 404 - recording doesn't exist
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


# Singleton instance
supabase_storage_service = SupabaseStorageService()
