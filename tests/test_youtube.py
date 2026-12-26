from doubletake.youtube import embed_url, media_ref, parse_video_id, video_id_from_ref

ID = "tXWKjdfgCM4"


def test_watch_link():
    assert parse_video_id(f"https://www.youtube.com/watch?v={ID}") == ID


def test_watch_link_with_extra_parameters():
    assert parse_video_id(f"https://m.youtube.com/watch?v={ID}&t=42s") == ID


def test_short_link_with_tracking():
    assert parse_video_id(f"https://youtu.be/{ID}?si=abc123") == ID


def test_shorts_and_embed_links():
    assert parse_video_id(f"https://www.youtube.com/shorts/{ID}") == ID
    assert parse_video_id(f"https://www.youtube.com/embed/{ID}") == ID


def test_not_youtube():
    assert parse_video_id(r"C:\dev\double-take\test_media\Sintel.2010.720p.mkv") is None
    assert parse_video_id(f"https://example.com/watch?v={ID}") is None
    assert parse_video_id("https://www.youtube.com/watch?v=tooshort") is None


def test_media_ref_round_trip():
    assert video_id_from_ref(media_ref(ID)) == ID
    assert video_id_from_ref("Sintel.2010.720p.mkv") is None


def test_embed_url_rounds_outward():
    url = embed_url(ID, 42.4, 46.6, pad=0.25)
    assert "start=42" in url and "end=47" in url


def test_embed_url_never_starts_before_zero():
    assert "start=0" in embed_url(ID, 0.1, 2.0, pad=0.25)