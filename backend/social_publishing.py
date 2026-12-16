"""Social media integration helpers for Meta (Facebook Pages) and Instagram Login.

Uses official Meta Graph API / Instagram API with Instagram Login endpoints:
- Facebook Pages: https://graph.facebook.com/{version}/...
- Instagram Login OAuth: https://www.instagram.com/oauth/authorize,
  https://api.instagram.com/oauth/access_token,
  https://graph.instagram.com/access_token,
  https://graph.instagram.com/refresh_access_token
- Instagram Content Publishing: POST /{ig_id}/media -> GET /{container_id}?fields=status_code,status -> POST /{ig_id}/media_publish

Never fabricates publishing success or swallows provider errors.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable


class IntegrationError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def normalize_scopes(raw_scopes: Any) -> list[str]:
    if isinstance(raw_scopes, (list, tuple, set)):
        items = [str(item).strip() for item in raw_scopes]
    elif isinstance(raw_scopes, str):
        items = [item.strip() for item in re.split(r"[\s,]+", raw_scopes.strip())]
    else:
        items = []
    seen: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.append(item)
    return seen


def validate_public_https_base(public_base: str) -> str:
    cleaned = str(public_base or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(cleaned)
    hostname = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or hostname in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
    ):
        raise IntegrationError(
            "MISSING_PUBLIC_URL",
            "Set PUBLIC_BASE_URL in backend/.env to your active public HTTPS URL so Meta can fetch media.",
        )
    return cleaned


def build_signed_public_media_url(
    asset_id: Any,
    tenant_id: int,
    secret_key: str,
    public_base_url: str,
    ttl_seconds: int = 1800,
) -> str:
    base = validate_public_https_base(public_base_url)
    expires = int(datetime.now(timezone.utc).timestamp()) + max(60, min(ttl_seconds, 3600))
    message = f"{asset_id}:{tenant_id}:{expires}".encode("utf-8")
    signature = hmac.new(str(secret_key).encode("utf-8"), message, hashlib.sha256).hexdigest()
    query = urllib.parse.urlencode({
        "tenant": str(tenant_id),
        "expires": expires,
        "signature": signature,
    })
    return f"{base}/api/media/public/{asset_id}?{query}"


def prepare_instagram_image_asset(
    cursor: Any,
    tenant_id: int,
    user_id: int,
    asset_id: uuid.UUID,
    storage_name: str,
    original_name: str,
    mime_type: str,
    upload_dir: Path,
) -> tuple[uuid.UUID, Path, str]:
    """Ensure an image asset is a JPEG <= 8 MB for Instagram Graph API ingestion."""
    if not storage_name or Path(storage_name).name != storage_name:
        raise IntegrationError("UNSUPPORTED_MEDIA", "Invalid Instagram media storage path.")
    media_path = upload_dir / storage_name
    if not media_path.is_file():
        raise IntegrationError("UNSUPPORTED_MEDIA", "The attached Instagram image file is missing.")

    if mime_type == "image/jpeg":
        if media_path.stat().st_size > 8 * 1024 * 1024:
            raise IntegrationError("UNSUPPORTED_MEDIA", "Instagram JPEG images must be 8 MB or smaller.")
        return asset_id, media_path, "image/jpeg"

    if mime_type not in {"image/png", "image/webp"}:
        raise IntegrationError(
            "UNSUPPORTED_MEDIA",
            "Instagram image publishing supports JPEG, PNG, and WebP images.",
        )

    try:
        from PIL import Image
    except ImportError as exc:
        raise IntegrationError(
            "UNSUPPORTED_MEDIA",
            "Instagram requires JPEG images (Pillow is unavailable for automatic PNG/WebP conversion).",
        ) from exc

    converted_id = uuid.uuid4()
    converted_name = f"{converted_id.hex}.jpg"
    converted_path = upload_dir / converted_name
    try:
        with Image.open(media_path) as img:
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.split()[3])
                rgb = background
            else:
                rgb = img.convert("RGB")
            rgb.save(converted_path, format="JPEG", quality=92, optimize=True)
        size = converted_path.stat().st_size
        if size <= 0 or size > 8 * 1024 * 1024:
            converted_path.unlink(missing_ok=True)
            raise IntegrationError("UNSUPPORTED_MEDIA", "Converted JPEG exceeds Instagram's 8 MB limit.")
        jpeg_original = f"{Path(original_name or 'image').stem}-ig.jpg"[:255]
        cursor.execute(
            """
            INSERT INTO media_assets
                (id, tenant_id, uploaded_by, storage_name, original_name, mime_type, file_size)
            VALUES (%s, %s, %s, %s, %s, 'image/jpeg', %s)
            """,
            (converted_id, tenant_id, user_id, converted_name, jpeg_original, size),
        )
        return converted_id, converted_path, "image/jpeg"
    except IntegrationError:
        raise
    except Exception as exc:
        converted_path.unlink(missing_ok=True)
        raise IntegrationError(
            "UNSUPPORTED_MEDIA",
            f"Could not convert {mime_type} image to JPEG for Instagram.",
        ) from exc


def refresh_instagram_long_lived_token(
    access_token: str,
    api_json_fn: Callable[..., dict[str, Any]],
) -> tuple[str, int]:
    """Refresh an active long-lived Instagram token via graph.instagram.com/refresh_access_token."""
    refreshed = api_json_fn(
        "https://graph.instagram.com/refresh_access_token",
        params={
            "grant_type": "ig_refresh_token",
            "access_token": access_token,
        },
    )
    new_token = str(refreshed.get("access_token") or "").strip()
    expires_in = int(refreshed.get("expires_in") or 0)
    if not new_token:
        raise IntegrationError("TOKEN_REFRESH_FAILED", "Instagram did not return a refreshed access token.")
    return new_token, expires_in


def ensure_instagram_connection_valid(
    cursor: Any,
    tenant_id: int,
    fernet: Any,
    api_json_fn: Callable[..., dict[str, Any]],
    *,
    external_account_id: str | None = None,
    require_publish_scope: bool = True,
) -> tuple[str, str, dict[str, Any]]:
    """Load, validate expiry, optionally refresh, and verify scopes for an Instagram connection."""
    if external_account_id:
        cursor.execute(
            """
            SELECT external_account_id, credentials_ciphertext, metadata, expires_at, updated_at, account_name
            FROM provider_connections
            WHERE tenant_id=%s AND provider='instagram' AND external_account_id=%s
            LIMIT 1
            """,
            (tenant_id, str(external_account_id)),
        )
    else:
        cursor.execute(
            """
            SELECT external_account_id, credentials_ciphertext, metadata, expires_at, updated_at, account_name
            FROM provider_connections
            WHERE tenant_id=%s AND provider='instagram'
            ORDER BY updated_at DESC LIMIT 1
            """,
            (tenant_id,),
        )
    row = cursor.fetchone()
    if not row:
        raise IntegrationError("NOT_CONNECTED", "Instagram is not connected for this company.")

    ig_id, ciphertext, metadata, expires_at, updated_at, account_name = row
    metadata = metadata if isinstance(metadata, dict) else {}
    now = datetime.now(timezone.utc)

    if expires_at is not None and expires_at <= now:
        cursor.execute(
            """
            UPDATE social_accounts SET status='expired', updated_at=NOW()
            WHERE tenant_id=%s AND platform='instagram' AND external_account_id=%s
            """,
            (tenant_id, str(ig_id)),
        )
        raise IntegrationError(
            "TOKEN_EXPIRED",
            "Instagram authorization has expired. Reconnect your Instagram Business account.",
        )

    try:
        credentials = json.loads(fernet.decrypt(ciphertext.encode()).decode())
    except Exception as exc:
        raise IntegrationError(
            "CREDENTIALS_UNREADABLE",
            "Stored Instagram credentials cannot be decrypted. Reconnect Instagram.",
        ) from exc

    access_token = str(credentials.get("access_token") or "").strip()
    if not access_token:
        raise IntegrationError("TOKEN_MISSING", "Instagram access token is missing. Reconnect Instagram.")

    scopes = normalize_scopes(metadata.get("scopes"))
    if require_publish_scope and "instagram_business_content_publish" not in scopes:
        raise IntegrationError(
            "MISSING_SCOPE",
            "Instagram connection lacks instagram_business_content_publish permission. Reconnect Instagram and approve content publishing.",
        )

    # Refresh automatically if expiring within 14 days and token is at least 24 hours old.
    if (
        expires_at is not None
        and expires_at - now <= timedelta(days=14)
        and (updated_at is None or now - updated_at >= timedelta(hours=24))
    ):
        try:
            new_token, expires_in = refresh_instagram_long_lived_token(access_token, api_json_fn)
            credentials["access_token"] = new_token
            new_expires_at = now + timedelta(seconds=expires_in) if expires_in else expires_at
            encrypted = fernet.encrypt(json.dumps(credentials).encode()).decode()
            cursor.execute(
                """
                UPDATE provider_connections
                SET credentials_ciphertext=%s, expires_at=%s, updated_at=NOW()
                WHERE tenant_id=%s AND provider='instagram' AND external_account_id=%s
                """,
                (encrypted, new_expires_at, tenant_id, str(ig_id)),
            )
            access_token = new_token
        except Exception:
            # Keep using the unexpired token if refresh momentarily fails.
            pass

    return str(ig_id), access_token, {**metadata, "account_name": account_name, "scopes": scopes}


def poll_instagram_container(
    graph_base: str,
    container_id: str,
    access_token: str,
    api_json_fn: Callable[..., dict[str, Any]],
    *,
    is_video: bool = False,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Poll Instagram media container until status_code is FINISHED."""
    max_attempts = 15 if is_video else 6
    delay = 2.0 if is_video else 0.75
    last_status = "IN_PROGRESS"
    for attempt in range(max_attempts):
        status_data = api_json_fn(
            f"{graph_base}/{container_id}",
            params={
                "fields": "status_code,status",
                "access_token": access_token,
            },
        )
        status_code = str(status_data.get("status_code") or "").upper()
        status_detail = str(status_data.get("status") or "").strip()
        if status_code == "FINISHED":
            return
        if status_code in {"ERROR", "EXPIRED"}:
            detail_msg = f" ({status_detail})" if status_detail else ""
            raise IntegrationError(
                "CONTAINER_FAILED",
                f"Instagram media container failed with status {status_code}{detail_msg}.",
            )
        # Some immediate image endpoints omit status_code when mocked or already ready.
        if not status_code and not is_video:
            return
        last_status = status_code or "IN_PROGRESS"
        if attempt < max_attempts - 1:
            sleep_fn(delay)

    raise IntegrationError(
        "CONTAINER_TIMEOUT",
        f"Instagram media processing did not finish in time (last status: {last_status}). Try publishing again shortly.",
    )


def publish_to_instagram(
    *,
    cursor: Any,
    tenant_id: int,
    user_id: int,
    caption: str,
    media_ids: list[uuid.UUID],
    fernet: Any,
    secret_key: str,
    upload_dir: Path,
    api_json_fn: Callable[..., dict[str, Any]],
    external_account_id: str | None = None,
    graph_version: str | None = None,
    public_base_url: str | None = None,
) -> str:
    """Publish an image, carousel of images, or Reel video to Instagram Business via Instagram Login."""
    if not media_ids:
        raise IntegrationError(
            "UNSUPPORTED_MEDIA",
            "Instagram publishing requires at least one attached image (JPEG/PNG/WebP) or video (MP4/MOV).",
        )
    if len(media_ids) > 10:
        raise IntegrationError("UNSUPPORTED_MEDIA", "Instagram supports up to 10 items per carousel post.")

    ig_id, access_token, _meta = ensure_instagram_connection_valid(
        cursor,
        tenant_id,
        fernet,
        api_json_fn,
        external_account_id=external_account_id,
        require_publish_scope=True,
    )

    cursor.execute(
        """
        SELECT id, storage_name, original_name, mime_type, file_size
        FROM media_assets
        WHERE tenant_id=%s AND id=ANY(%s)
        """,
        (tenant_id, media_ids),
    )
    by_id = {row[0]: row for row in cursor.fetchall()}
    if len(by_id) != len(media_ids):
        raise IntegrationError("UNSUPPORTED_MEDIA", "One or more attached media files could not be found.")

    ordered = [by_id[mid] for mid in media_ids]
    videos = [row for row in ordered if str(row[3] or "").startswith("video/")]
    images = [row for row in ordered if str(row[3] or "").startswith("image/")]

    if videos and images:
        raise IntegrationError(
            "UNSUPPORTED_MEDIA",
            "Do not mix videos and images in the same Instagram post.",
        )
    if videos and len(videos) > 1:
        raise IntegrationError(
            "UNSUPPORTED_MEDIA",
            "Instagram Reels publishing supports one video per post.",
        )

    public_base = public_base_url if public_base_url is not None else os.getenv("PUBLIC_BASE_URL", "")
    version = (graph_version or os.getenv("INSTAGRAM_GRAPH_VERSION", "v27.0")).strip()
    graph_base = f"https://graph.instagram.com/{version}"

    if videos:
        asset_id, storage_name, _orig, mime_type, _size = videos[0]
        if mime_type not in {"video/mp4", "video/quicktime"}:
            raise IntegrationError(
                "UNSUPPORTED_MEDIA",
                "Instagram Reels publishing supports MP4 and MOV video files.",
            )
        if not storage_name or Path(storage_name).name != storage_name:
            raise IntegrationError("UNSUPPORTED_MEDIA", "Invalid Instagram video storage path.")
        video_path = upload_dir / storage_name
        if not video_path.is_file():
            raise IntegrationError("UNSUPPORTED_MEDIA", "The attached Instagram video file is missing.")
        if video_path.stat().st_size > 50 * 1024 * 1024:
            raise IntegrationError("UNSUPPORTED_MEDIA", "Instagram video upload here is limited to 50 MB.")

        video_url = build_signed_public_media_url(asset_id, tenant_id, secret_key, public_base)
        container = api_json_fn(
            f"{graph_base}/{ig_id}/media",
            form={
                "media_type": "REELS",
                "video_url": video_url,
                "caption": caption,
                "share_to_feed": "true",
                "access_token": access_token,
            },
        )
        creation_id = str(container.get("id") or "").strip()
        if not creation_id:
            raise IntegrationError("CONTAINER_FAILED", "Instagram did not return a Reel container ID.")
        poll_instagram_container(graph_base, creation_id, access_token, api_json_fn, is_video=True)
    elif len(images) == 1:
        asset_id, storage_name, orig_name, mime_type, _size = images[0]
        ready_id, _path, _ready_mime = prepare_instagram_image_asset(
            cursor, tenant_id, user_id, asset_id, storage_name, orig_name, mime_type, upload_dir
        )
        image_url = build_signed_public_media_url(ready_id, tenant_id, secret_key, public_base)
        container = api_json_fn(
            f"{graph_base}/{ig_id}/media",
            form={
                "image_url": image_url,
                "caption": caption,
                "access_token": access_token,
            },
        )
        creation_id = str(container.get("id") or "").strip()
        if not creation_id:
            raise IntegrationError("CONTAINER_FAILED", "Instagram did not return a media container ID.")
        poll_instagram_container(graph_base, creation_id, access_token, api_json_fn, is_video=False)
    else:
        # Carousel of 2..10 images
        child_ids: list[str] = []
        for asset_id, storage_name, orig_name, mime_type, _size in images:
            ready_id, _path, _ready_mime = prepare_instagram_image_asset(
                cursor, tenant_id, user_id, asset_id, storage_name, orig_name, mime_type, upload_dir
            )
            image_url = build_signed_public_media_url(ready_id, tenant_id, secret_key, public_base)
            item_container = api_json_fn(
                f"{graph_base}/{ig_id}/media",
                form={
                    "image_url": image_url,
                    "is_carousel_item": "true",
                    "access_token": access_token,
                },
            )
            child_id = str(item_container.get("id") or "").strip()
            if not child_id:
                raise IntegrationError("CONTAINER_FAILED", "Instagram did not return a carousel item container ID.")
            poll_instagram_container(graph_base, child_id, access_token, api_json_fn, is_video=False)
            child_ids.append(child_id)

        carousel_container = api_json_fn(
            f"{graph_base}/{ig_id}/media",
            form={
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
                "caption": caption,
                "access_token": access_token,
            },
        )
        creation_id = str(carousel_container.get("id") or "").strip()
        if not creation_id:
            raise IntegrationError("CONTAINER_FAILED", "Instagram did not return a carousel container ID.")
        poll_instagram_container(graph_base, creation_id, access_token, api_json_fn, is_video=False)

    published = api_json_fn(
        f"{graph_base}/{ig_id}/media_publish",
        form={
            "creation_id": creation_id,
            "access_token": access_token,
        },
    )
    post_id = str(published.get("id") or "").strip()
    if not post_id:
        raise IntegrationError("PROVIDER_ERROR", "Instagram did not confirm a published media ID.")
    return post_id


def publish_to_facebook(
    *,
    cursor: Any,
    tenant_id: int,
    message: str,
    media_ids: list[uuid.UUID],
    fernet: Any,
    upload_dir: Path,
    api_json_fn: Callable[..., dict[str, Any]],
    api_upload_fn: Callable[..., dict[str, Any]],
    external_account_id: str | None = None,
    graph_version: str | None = None,
) -> str:
    """Publish text, photos, or video to a connected Facebook Page while preserving existing Meta flow."""
    if external_account_id:
        cursor.execute(
            """
            SELECT external_account_id, credentials_ciphertext
            FROM provider_connections
            WHERE tenant_id=%s AND provider='meta' AND external_account_id=%s
            LIMIT 1
            """,
            (tenant_id, str(external_account_id)),
        )
    else:
        cursor.execute(
            """
            SELECT external_account_id, credentials_ciphertext
            FROM provider_connections
            WHERE tenant_id=%s AND provider='meta'
            ORDER BY updated_at DESC LIMIT 1
            """,
            (tenant_id,),
        )
    row = cursor.fetchone()
    if not row:
        raise IntegrationError("NOT_CONNECTED", "Facebook is not connected for this company.")

    page_id = str(row[0])
    credentials = json.loads(fernet.decrypt(row[1].encode()).decode())
    page_token = credentials.get("page_access_token")
    if not page_token:
        raise IntegrationError("TOKEN_MISSING", "The Facebook Page access token is unavailable.")

    version = (graph_version or os.getenv("META_GRAPH_VERSION", "v27.0")).strip()
    graph_base = f"https://graph.facebook.com/{version}"

    if not media_ids:
        result = api_json_fn(
            f"{graph_base}/{page_id}/feed",
            form={"message": message},
            bearer=page_token,
        )
        post_id = str(result.get("id") or "").strip()
        if not post_id:
            raise IntegrationError("PROVIDER_ERROR", "Facebook returned no post ID.")
        return post_id

    cursor.execute(
        """
        SELECT id, storage_name, original_name, mime_type, file_size
        FROM media_assets
        WHERE tenant_id=%s AND id=ANY(%s)
        """,
        (tenant_id, media_ids),
    )
    by_id = {r[0]: r for r in cursor.fetchall()}
    if len(by_id) != len(media_ids):
        raise IntegrationError("UNSUPPORTED_MEDIA", "One or more attached media files could not be found.")

    media_files = []
    for mid in media_ids:
        _id, storage_name, original_name, mime_type, _size = by_id[mid]
        if not storage_name or Path(storage_name).name != storage_name:
            raise IntegrationError("UNSUPPORTED_MEDIA", "Invalid media storage path.")
        media_path = upload_dir / storage_name
        if not media_path.is_file():
            raise IntegrationError("UNSUPPORTED_MEDIA", f"Media file is missing: {original_name}")
        actual_size = media_path.stat().st_size
        if actual_size > 50 * 1024 * 1024:
            raise IntegrationError("UNSUPPORTED_MEDIA", "Facebook upload is limited here to files up to 50 MB.")
        media_files.append((media_path, original_name, mime_type, actual_size))

    video_files = [item for item in media_files if str(item[2]).startswith("video/")]
    image_files = [item for item in media_files if str(item[2]).startswith("image/")]

    if video_files:
        if len(video_files) != 1 or len(media_files) != 1:
            raise IntegrationError(
                "UNSUPPORTED_MEDIA",
                "Publish one video per Facebook post. Do not mix videos and images.",
            )
        media_path, original_name, mime_type, _ = video_files[0]
        if mime_type not in ("video/mp4", "video/quicktime"):
            raise IntegrationError(
                "UNSUPPORTED_MEDIA",
                "Facebook video publishing currently supports MP4 and MOV files.",
            )
        with media_path.open("rb") as media_file:
            result = api_upload_fn(
                f"{graph_base}/{page_id}/videos",
                form={"description": message},
                filename=original_name,
                file_bytes=media_file.read(),
                mime_type=mime_type,
                bearer=page_token,
            )
        post_id = str(result.get("id") or "").strip()
    elif image_files and len(image_files) == len(media_files):
        attached_media = []
        for media_path, original_name, mime_type, _ in image_files:
            if mime_type not in ("image/jpeg", "image/png"):
                raise IntegrationError(
                    "UNSUPPORTED_MEDIA",
                    "Facebook image publishing currently supports JPEG and PNG files.",
                )
            with media_path.open("rb") as media_file:
                photo_result = api_upload_fn(
                    f"{graph_base}/{page_id}/photos",
                    form={"published": "false"},
                    filename=original_name,
                    file_bytes=media_file.read(),
                    mime_type=mime_type,
                    bearer=page_token,
                )
            photo_id = photo_result.get("id")
            if not photo_id:
                raise IntegrationError("PROVIDER_ERROR", "Facebook did not return an ID for an uploaded image.")
            attached_media.append({"media_fbid": str(photo_id)})

        result = api_json_fn(
            f"{graph_base}/{page_id}/feed",
            form={
                "message": message,
                "attached_media": json.dumps(attached_media),
            },
            bearer=page_token,
        )
        post_id = str(result.get("id") or "").strip()
    else:
        raise IntegrationError("UNSUPPORTED_MEDIA", "Unsupported Facebook media type.")

    if not post_id:
        raise IntegrationError("PROVIDER_ERROR", "Facebook returned no post ID.")
    return post_id
