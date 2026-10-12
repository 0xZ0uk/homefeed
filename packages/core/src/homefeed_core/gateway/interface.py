from typing import Protocol

from homefeed_core.gateway.models import ChannelUploads, Format, ResolvedUrl, Video

DEFAULT_UPLOADS_LIMIT = 30


class Gateway(Protocol):
    """The only way into YouTube.

    Every method either returns normalized dataclasses or raises a `GatewayError`
    subclass. Retries, rate limiting and failure recording happen inside.
    """

    def get_video(self, video_id: str) -> Video:
        """Full metadata for one video. Raises `UnavailableError` if it can't be watched."""
        ...

    def get_formats(self, video_id: str) -> list[Format]:
        """Playable streams for a video. URLs expire; see `Format.expires_at`."""
        ...

    def get_channel_uploads(
        self, channel_id: str, *, limit: int = DEFAULT_UPLOADS_LIMIT
    ) -> ChannelUploads:
        """The channel and its most recent `limit` uploads (videos tab), newest first."""
        ...

    def resolve_url(self, url: str) -> ResolvedUrl:
        """Identify what a YouTube URL (video, channel, playlist) points to.

        Channel URLs in any form (`/@handle`, `/c/name`, `/user/name`, `/channel/UC...`)
        resolve to the canonical channel. Raises `UnsupportedUrlError` for anything else.
        """
        ...
