"""
Avatar Sync Service

Downloads user avatars from OAuth providers (Google, etc.) and caches them
in Supabase Storage to avoid rate limiting from external CDNs.

Flow:
1. User authenticates via OAuth (Google)
2. On /users/sync, check if avatar needs syncing
3. If original avatar URL changed or cache is stale (>24h), re-sync
4. Download from Google CDN, upload to Supabase Storage
5. Update user.avatar_url to point to Supabase Storage

Benefits:
- No rate limiting from Google (429 errors)
- Faster loading (same origin)
- Works offline/cached better
- Privacy: avatars served from your domain
"""

import logging
from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# Bucket for user avatars
AVATARS_BUCKET = "user-avatars"

# Re-sync avatar if older than this
AVATAR_CACHE_DURATION = timedelta(hours=24)


class AvatarSyncService:
    """
    Handles downloading and caching user avatars to Supabase Storage.
    """

    def __init__(self):
        self._base_url = settings.SUPABASE_URL
        self._service_key = settings.SUPABASE_SERVICE_ROLE_KEY

    @property
    def _storage_url(self) -> str:
        return f"{self._base_url}/storage/v1"

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._service_key}",
            "apikey": self._service_key,
        }

    async def ensure_bucket_exists(self) -> bool:
        """Ensure the avatars bucket exists, create if not."""
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self._storage_url}/bucket/{AVATARS_BUCKET}",
                    headers=self._headers,
                )

                if response.status_code == 200:
                    return True

                if response.status_code in (400, 404):
                    create_response = await client.post(
                        f"{self._storage_url}/bucket",
                        headers=self._headers,
                        json={
                            "id": AVATARS_BUCKET,
                            "name": AVATARS_BUCKET,
                            "public": True,
                        },
                    )

                    if create_response.status_code in (200, 201):
                        logger.info(f"Created bucket '{AVATARS_BUCKET}'")
                        return True

                    logger.error(f"Failed to create avatars bucket: {create_response.text}")
                    return False

                return False

        except Exception as e:
            logger.exception(f"Error ensuring avatars bucket exists: {e}")
            return False

    def should_sync_avatar(
        self,
        original_avatar_url: Optional[str],
        current_original_url: Optional[str],
        avatar_synced_at: Optional[datetime],
    ) -> bool:
        """
        Determine if avatar should be re-synced.

        Returns True if:
        - Original URL changed (user updated their Google profile picture)
        - Cache is stale (older than AVATAR_CACHE_DURATION)
        - Never synced before
        """
        if not original_avatar_url:
            return False

        # Never synced
        if not avatar_synced_at:
            return True

        # Original URL changed
        if original_avatar_url != current_original_url:
            return True

        # Cache is stale
        if datetime.utcnow() - avatar_synced_at > AVATAR_CACHE_DURATION:
            return True

        return False

    async def download_avatar(self, url: str) -> tuple[bytes, str] | None:
        """
        Download avatar from external URL.

        Returns:
            Tuple of (image_bytes, content_type) or None on failure.
        """
        if not url:
            return None

        try:
            async with httpx.AsyncClient(follow_redirects=True) as client:
                response = await client.get(url, timeout=30.0)

                if response.status_code == 200:
                    content_type = response.headers.get("content-type", "image/jpeg")
                    return response.content, content_type

                logger.warning(f"Failed to download avatar: {response.status_code}")
                return None

        except Exception as e:
            logger.exception(f"Error downloading avatar from {url}: {e}")
            return None

    async def upload_avatar(
        self,
        user_id: UUID,
        image_data: bytes,
        content_type: str = "image/jpeg",
    ) -> str | None:
        """
        Upload avatar to Supabase Storage.

        Returns:
            Public URL of the uploaded avatar, or None on failure.
        """
        if not image_data:
            return None

        try:
            if not await self.ensure_bucket_exists():
                return None

            # Determine file extension from content type
            ext = "jpg"
            if "png" in content_type:
                ext = "png"
            elif "gif" in content_type:
                ext = "gif"
            elif "webp" in content_type:
                ext = "webp"

            file_path = f"{user_id}.{ext}"
            upload_url = f"{self._storage_url}/object/{AVATARS_BUCKET}/{file_path}"

            async with httpx.AsyncClient() as client:
                response = await client.post(
                    upload_url,
                    headers={
                        **self._headers,
                        "Content-Type": content_type,
                        "x-upsert": "true",
                    },
                    content=image_data,
                    timeout=60.0,
                )

                if response.status_code in (200, 201):
                    public_url = f"{self._base_url}/storage/v1/object/public/{AVATARS_BUCKET}/{file_path}"
                    logger.info(f"Uploaded avatar for user {user_id}")
                    return public_url

                logger.error(f"Failed to upload avatar: {response.status_code} - {response.text}")
                return None

        except Exception as e:
            logger.exception(f"Error uploading avatar for user {user_id}: {e}")
            return None

    async def sync_avatar(
        self,
        user_id: UUID,
        original_url: str,
    ) -> str | None:
        """
        Download avatar from original URL and upload to Supabase Storage.

        Args:
            user_id: User's UUID
            original_url: Original avatar URL (e.g., Google CDN)

        Returns:
            Cached avatar URL (Supabase Storage) or None on failure.
        """
        if not original_url:
            return None

        logger.info(f"Syncing avatar for user {user_id} from {original_url[:50]}...")

        # Download from original source
        result = await self.download_avatar(original_url)
        if not result:
            logger.warning(f"Could not download avatar for user {user_id}")
            return None

        image_data, content_type = result

        # Upload to Supabase Storage
        cached_url = await self.upload_avatar(user_id, image_data, content_type)
        if not cached_url:
            logger.warning(f"Could not upload avatar for user {user_id}")
            return None

        logger.info(f"Avatar synced for user {user_id}: {cached_url}")
        return cached_url


# Singleton instance
avatar_sync_service = AvatarSyncService()
