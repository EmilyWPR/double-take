"""YouTube links: finding the video ID and building embed links. No Anki code."""
import math
import re
from urllib.parse import parse_qs, urlparse

from .media import PAD

PREFIX = "youtube:"   # how notes store a YouTube video in the MediaFile field
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def parse_video_id(text: str) -> str | None:
    """The 11-character video ID from a YouTube link, or None if it isn't one."""
    try:
        url = urlparse(text.strip())
    except ValueError:
        return None
    host = (url.hostname or "").lower()
    for prefix in ("www.", "m."):
        host = host.removeprefix(prefix)

    candidate = ""
    if host == "youtu.be":
        candidate = url.path.lstrip("/").split("/")[0]
    elif host in ("youtube.com", "youtube-nocookie.com"):
        if url.path == "/watch":
            candidate = parse_qs(url.query).get("v", [""])[0]
        else:
            parts = url.path.strip("/").split("/")
            if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live"):
                candidate = parts[1]
    return candidate if _ID_RE.match(candidate) else None


def media_ref(video_id: str) -> str:
    """What to store in a note's MediaFile field."""
    return PREFIX + video_id


def video_id_from_ref(media: str) -> str | None:
    """The video ID if MediaFile holds a YouTube video, otherwise None."""
    return media[len(PREFIX):] if media.startswith(PREFIX) else None


def embed_url(video_id: str, start: float, end: float, pad: float = PAD) -> str:
    """An embed link that plays one line. YouTube's start/end take whole seconds,
    so the clip is rounded outward to never cut off words."""
    start_s = max(0, math.floor(start - pad))
    end_s = math.ceil(end + pad)
    return (f"https://www.youtube.com/embed/{video_id}"
            f"?start={start_s}&end={end_s}&autoplay=1&rel=0")