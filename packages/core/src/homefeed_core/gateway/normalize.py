"""Turn raw extractor info dicts (yt-dlp's JSON shape) into domain dataclasses.

Pure functions over plain dicts, so they are tested against recorded responses.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

from homefeed_core.gateway.errors import ExtractionError
from homefeed_core.gateway.models import (
    Channel,
    ChannelUploads,
    Chapter,
    Format,
    FormatKind,
    LiveStatus,
    UploadSummary,
    Video,
)
from homefeed_core.gateway.urls import CHANNEL_ID, channel_url

Info = Mapping[str, Any]

_LIVE_STATUSES: set[str] = {"not_live", "is_live", "is_upcoming", "was_live", "post_live"}
_AUDIO_CONTAINERS = {"m4a": "mp4", "mp4": "mp4", "webm": "webm", "weba": "webm"}


def video_from_info(info: Info) -> Video:
    video_id = _require_str(info, "id")
    return Video(
        id=video_id,
        title=_require_str(info, "title"),
        channel_id=_require_str(info, "channel_id"),
        channel_title=_str(info, "channel") or _str(info, "uploader") or "",
        channel_handle=_handle(info),
        description=_str(info, "description"),
        duration_seconds=_int(info, "duration"),
        published_at=_published_at(info),
        thumbnail_url=_str(info, "thumbnail") or _best_thumbnail(info),
        live_status=_live_status(info) or "not_live",
        is_short=_str(info, "media_type") == "short",
        view_count=_int(info, "view_count"),
        tags=tuple(t for t in _list(info, "tags") if isinstance(t, str)),
        chapters=tuple(_chapters(info)),
    )


def formats_from_info(info: Info) -> list[Format]:
    """Playable formats, skipping storyboards and entries without a URL."""
    formats: list[Format] = []
    for raw in _list(info, "formats"):
        if isinstance(raw, Mapping):
            fmt = _format(cast(Info, raw))
            if fmt is not None:
                formats.append(fmt)
    return formats


def channel_from_info(info: Info) -> Channel:
    """The channel described by a channel page (tab) response."""
    channel_id = _str(info, "channel_id") or _str(info, "id")
    if channel_id is None or not CHANNEL_ID.match(channel_id):
        raise ExtractionError(f"Channel response has no channel id (got {channel_id!r})")
    return Channel(
        id=channel_id,
        title=_str(info, "channel") or _str(info, "uploader") or _str(info, "title") or "",
        handle=_handle(info),
        url=channel_url(channel_id),
        thumbnail_url=_channel_avatar(info),
        description=_str(info, "description"),
    )


def channel_uploads_from_info(info: Info) -> ChannelUploads:
    uploads: list[UploadSummary] = []
    for raw in _list(info, "entries"):
        if not isinstance(raw, Mapping):
            continue
        entry = cast(Info, raw)
        video_id, title = _str(entry, "id"), _str(entry, "title")
        if video_id is None or title is None:
            continue
        uploads.append(
            UploadSummary(
                id=video_id,
                title=title,
                duration_seconds=_int(entry, "duration"),
                view_count=_int(entry, "view_count"),
                thumbnail_url=_best_thumbnail(entry),
                published_at=_published_at(entry),
                live_status=_live_status(entry),
            )
        )
    return ChannelUploads(channel=channel_from_info(info), videos=uploads)


def _format(raw: Info) -> Format | None:
    url, itag = _str(raw, "url"), _str(raw, "format_id")
    if url is None or itag is None:
        return None
    if raw.get("protocol") == "mhtml":  # storyboard images
        return None
    vcodec, acodec = _codec(raw, "vcodec"), _codec(raw, "acodec")
    kind: FormatKind
    if vcodec and acodec:
        kind = "muxed"
    elif vcodec:
        kind = "video"
    elif acodec or _codec(raw, "audio_ext"):  # HLS audio omits acodec
        kind = "audio"
    elif _codec(raw, "video_ext"):
        kind = "video"
    else:
        return None
    ext = _str(raw, "ext") or "mp4"
    container = _AUDIO_CONTAINERS.get(ext, ext)
    tbr = raw.get("tbr")
    headers = raw.get("http_headers")
    return Format(
        itag=itag,
        kind=kind,
        url=url,
        protocol=_str(raw, "protocol") or "https",
        mime_type=f"{'audio' if kind == 'audio' else 'video'}/{container}",
        codecs=", ".join(c for c in (vcodec, acodec) if c),
        width=_int(raw, "width"),
        height=_int(raw, "height"),
        fps=_float(raw, "fps"),
        bitrate=round(tbr * 1000) if isinstance(tbr, int | float) and tbr > 0 else None,
        filesize=_int(raw, "filesize") or _int(raw, "filesize_approx"),
        audio_sample_rate=_int(raw, "asr"),
        audio_channels=_int(raw, "audio_channels"),
        language=_str(raw, "language"),
        dynamic_range=_str(raw, "dynamic_range"),
        is_drc=itag.endswith("-drc"),
        note=_str(raw, "format_note"),
        expires_at=_url_expiry(url),
        http_headers=(
            {str(k): str(v) for k, v in cast(Info, headers).items()}
            if isinstance(headers, Mapping)
            else {}
        ),
    )


def _codec(raw: Info, key: str) -> str | None:
    value = _str(raw, key)
    return None if value in (None, "none") else value


def _url_expiry(url: str) -> datetime | None:
    """googlevideo URLs carry their expiry as `expire=` or a `/expire/<ts>/` path part."""
    parts = urlsplit(url)
    values = parse_qs(parts.query).get("expire")
    if not values:
        segments = parts.path.split("/")
        if "expire" in segments:
            index = segments.index("expire")
            values = segments[index + 1 : index + 2]
    if values and values[0].isdigit():
        return datetime.fromtimestamp(int(values[0]), UTC)
    return None


def _published_at(info: Info) -> datetime | None:
    for key in ("timestamp", "release_timestamp"):
        value = info.get(key)
        if isinstance(value, int | float) and not isinstance(value, bool):
            return datetime.fromtimestamp(value, UTC)
    for key in ("upload_date", "release_date"):
        value = _str(info, key)
        if value and len(value) == 8 and value.isdigit():
            return datetime.strptime(value, "%Y%m%d").replace(tzinfo=UTC)
    return None


def _live_status(info: Info) -> LiveStatus | None:
    value = _str(info, "live_status")
    if value in _LIVE_STATUSES:
        return cast(LiveStatus, value)
    if info.get("is_live") is True:
        return "is_live"
    return None


def _handle(info: Info) -> str | None:
    for key in ("uploader_id", "channel_handle"):
        value = _str(info, key)
        if value and value.startswith("@"):
            return value
    return None


def _chapters(info: Info) -> list[Chapter]:
    chapters: list[Chapter] = []
    for raw in _list(info, "chapters"):
        if not isinstance(raw, Mapping):
            continue
        entry = cast(Info, raw)
        start, end = _float(entry, "start_time"), _float(entry, "end_time")
        if start is not None and end is not None:
            chapters.append(Chapter(_str(entry, "title") or "", start, end))
    return chapters


def _best_thumbnail(info: Info) -> str | None:
    best: tuple[int, str] | None = None
    for raw in _list(info, "thumbnails"):
        if not isinstance(raw, Mapping):
            continue
        thumb = cast(Info, raw)
        url = _str(thumb, "url")
        if url is None:
            continue
        area = (_int(thumb, "width") or 0) * (_int(thumb, "height") or 0)
        if best is None or area >= best[0]:
            best = (area, url)
    return best[1] if best else None


def _channel_avatar(info: Info) -> str | None:
    for raw in _list(info, "thumbnails"):
        if isinstance(raw, Mapping):
            thumb = cast(Info, raw)
            if _str(thumb, "id") == "avatar_uncropped":
                return _str(thumb, "url")
    return None


def _require_str(info: Info, key: str) -> str:
    value = _str(info, key)
    if value is None:
        raise ExtractionError(f"Extractor response is missing {key!r}")
    return value


def _str(info: Info, key: str) -> str | None:
    value = info.get(key)
    return value if isinstance(value, str) and value else None


def _int(info: Info, key: str) -> int | None:
    value = info.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return int(value)


def _float(info: Info, key: str) -> float | None:
    value = info.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _list(info: Info, key: str) -> list[Any]:
    value = info.get(key)
    return cast(list[Any], value) if isinstance(value, list) else []
