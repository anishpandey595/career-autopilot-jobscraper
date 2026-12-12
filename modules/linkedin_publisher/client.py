"""Official LinkedIn REST API client (posts, 2-step image upload, first comment)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from modules.linkedin_publisher.models import PostDraft, PublishResult, PublishStatus

LINKEDIN_REST_BASE = "https://api.linkedin.com/rest"
DEFAULT_API_VERSION = "202605"
MAX_IMAGE_BYTES = 8 * 1024 * 1024  # 8 MB

_ALLOWED_IMAGE_MIMES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


class LinkedInAPIError(RuntimeError):
    """Structured error from Official LinkedIn REST API."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(f"LinkedIn API HTTP {status_code}: {message}")


def _map_http_error(resp: requests.Response) -> LinkedInAPIError:
    code = resp.status_code
    hints = {
        401: "Unauthorized — access token is invalid or expired. Re-run 'auth'.",
        403: "Forbidden — missing w_member_social scope or Share on LinkedIn product.",
        426: "Upgrade Required — LINKEDIN_API_VERSION is sunset; update LINKEDIN_API_VERSION in .env.",
        429: "Rate Limited — LinkedIn API quota exceeded; retry later.",
    }
    if code >= 500:
        detail = "LinkedIn server error (5xx); retry later."
    else:
        detail = hints.get(code, resp.text[:200] or "Request rejected.")
    return LinkedInAPIError(code, detail)


class LinkedInClient:
    """Official LinkedIn REST API v202605+ client using requests."""

    def __init__(
        self,
        access_token: str,
        person_urn: str,
        api_version: str | None = None,
        timeout: float = 20.0,
    ) -> None:
        if not access_token or not person_urn:
            raise ValueError("access_token and person_urn are required.")
        self.access_token = access_token.strip()
        self.person_urn = person_urn.strip()
        self.api_version = (
            api_version
            or os.getenv("LINKEDIN_API_VERSION", DEFAULT_API_VERSION).strip()
            or DEFAULT_API_VERSION
        )
        self.timeout = timeout

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "LinkedIn-Version": self.api_version,
            "X-Restli-Protocol-Version": "2.0.0",
            "Content-Type": "application/json",
        }
        if extra:
            headers.update(extra)
        return headers

    def upload_image(self, image_path: str | Path) -> str:
        """Upload PNG/JPG/WEBP under 8 MB via 2-step /rest/images?action=initializeUpload + PUT."""
        path = Path(image_path)
        if not path.is_file():
            raise ValueError(f"Image file not found: {path}")

        ext = path.suffix.lower()
        mime = _ALLOWED_IMAGE_MIMES.get(ext)
        if not mime:
            raise ValueError(
                f"Unsupported image extension '{ext}'. Allowed: {sorted(_ALLOWED_IMAGE_MIMES)}"
            )

        data = path.read_bytes()
        if len(data) == 0 or len(data) > MAX_IMAGE_BYTES:
            raise ValueError(
                f"Image size ({len(data)} bytes) must be between 1 byte and {MAX_IMAGE_BYTES} bytes."
            )

        init_url = f"{LINKEDIN_REST_BASE}/images?action=initializeUpload"
        init_payload = {"initializeUploadRequest": {"owner": self.person_urn}}
        try:
            init_resp = requests.post(
                init_url,
                json=init_payload,
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise LinkedInAPIError(0, f"Network error during initializeUpload: {exc}") from exc

        if init_resp.status_code >= 400:
            raise _map_http_error(init_resp)

        val = (init_resp.json() or {}).get("value") or {}
        upload_url = str(val.get("uploadUrl") or "").strip()
        image_urn = str(val.get("image") or "").strip()
        if not upload_url or not image_urn:
            raise LinkedInAPIError(502, "initializeUpload response missing uploadUrl or image URN.")

        try:
            put_resp = requests.put(
                upload_url,
                data=data,
                headers={
                    "Authorization": f"Bearer {self.access_token}",
                    "Content-Type": mime,
                },
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise LinkedInAPIError(0, f"Network error during binary image upload: {exc}") from exc

        if put_resp.status_code >= 400:
            raise _map_http_error(put_resp)

        return image_urn

    def create_post(self, post_text: str, image_urn: str | None = None) -> str:
        """Create a LinkedIn post via POST /rest/posts and return its post URN."""
        payload: dict[str, Any] = {
            "author": self.person_urn,
            "commentary": post_text,
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        if image_urn:
            payload["content"] = {"media": {"id": image_urn}}

        try:
            resp = requests.post(
                f"{LINKEDIN_REST_BASE}/posts",
                json=payload,
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise LinkedInAPIError(0, f"Network error during create_post: {exc}") from exc

        if resp.status_code >= 400:
            raise _map_http_error(resp)

        post_urn = (
            resp.headers.get("x-restli-id")
            or resp.headers.get("X-RestLi-Id")
            or ""
        ).strip()
        if not post_urn and resp.text:
            try:
                post_urn = str((resp.json() or {}).get("id") or "").strip()
            except ValueError:
                post_urn = ""
        if not post_urn:
            raise LinkedInAPIError(502, "create_post succeeded but response lacked post URN.")
        return post_urn

    def create_first_comment(self, post_urn: str, comment_text: str) -> str:
        """Post first comment on a published LinkedIn post."""
        encoded_urn = quote(post_urn, safe="")
        url = f"{LINKEDIN_REST_BASE}/socialActions/{encoded_urn}/comments"
        payload = {
            "actor": self.person_urn,
            "message": {"text": comment_text},
        }
        try:
            resp = requests.post(
                url,
                json=payload,
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise LinkedInAPIError(0, f"Network error during create_first_comment: {exc}") from exc

        if resp.status_code >= 400:
            raise _map_http_error(resp)

        comment_urn = (
            resp.headers.get("x-restli-id")
            or resp.headers.get("X-RestLi-Id")
            or ""
        ).strip()
        if not comment_urn and resp.text:
            try:
                comment_urn = str((resp.json() or {}).get("id") or "").strip()
            except ValueError:
                comment_urn = ""
        return comment_urn

    def publish_draft(self, draft: PostDraft) -> PublishResult:
        """Publish a PostDraft (optional image -> post -> graceful first comment)."""
        image_urn: str | None = None
        if draft.image_path:
            image_urn = self.upload_image(draft.image_path)

        post_urn = self.create_post(draft.post_text, image_urn=image_urn)

        comment_posted = False
        comment_urn: str | None = None
        comment_warning: str | None = None
        ready_to_paste: str | None = None

        if draft.first_comment_text.strip():
            try:
                comment_urn = self.create_first_comment(post_urn, draft.first_comment_text)
                comment_posted = True
            except LinkedInAPIError as exc:
                comment_warning = str(exc)
                ready_to_paste = draft.first_comment_text

        return PublishResult(
            dry_run=False,
            post_published=True,
            post_urn=post_urn,
            image_urn=image_urn,
            comment_posted=comment_posted,
            comment_urn=comment_urn,
            comment_warning=comment_warning,
            ready_to_paste_comment=ready_to_paste,
            status=PublishStatus.PUBLISHED,
            message=f"Published post {post_urn}"
            + (" (comment degraded — paste manually)" if comment_warning else ""),
        )
