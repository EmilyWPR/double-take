import os
import re


def find_subtitles(media_path: str, lang: str) -> str | None:
    """Look next to the movie for a matching subtitle file.

    For Sintel.mkv and lang "es", finds Sintel.es.srt, Sintel_es.srt, or Sintel-es.srt
    (ignoring upper/lowercase). Returns None if nothing matches.
    """
    folder, filename = os.path.split(media_path)
    base = os.path.splitext(filename)[0].lower()
    lang = lang.lower()
    wanted = {f"{base}{sep}{lang}.srt" for sep in (".", "_", "-")}
    for name in sorted(os.listdir(folder or ".")):
        if name.lower() in wanted:
            return os.path.join(folder, name)
    return None


def deck_name_from_media(media_path: str) -> str:
    """"El.Laberinto_del_Fauno.mkv" -> "Movies::El Laberinto del Fauno"."""
    base = os.path.splitext(os.path.basename(media_path))[0]
    title = re.sub(r"[._:]+", " ", base).strip()   # ":" would create extra sub-decks
    return f"Movies::{title}"


def youtube_deck_name(video_id: str) -> str:
    """"tXWKjdfgCM4" -> "Movies::YouTube tXWKjdfgCM4"."""
    return f"Movies::YouTube {video_id}"


def escape_search(text: str) -> str:
    """Escape Anki's special search characters so text is matched literally.

    _ and * are wildcards. The backslash goes first, so the ones added for the
    other characters aren't escaped again.
    """
    for char in ("\\", '"', "_", "*"):
        text = text.replace(char, "\\" + char)
    return text


def scene_deck_name(deck_name: str, number: int, total: int) -> str:
    """"Movies::Sintel", 3, 120 -> "Movies::Sintel::Scene 003" (sorts correctly)."""
    width = max(2, len(str(total)))
    return f"{deck_name}::Scene {number:0{width}d}"