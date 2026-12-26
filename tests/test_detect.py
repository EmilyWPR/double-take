from doubletake.detect import (deck_name_from_media, escape_search, find_subtitles,
                               scene_deck_name, youtube_deck_name)


def test_finds_matching_subtitles(tmp_path):
    movie = tmp_path / "Sintel.mkv"
    movie.write_text("")
    (tmp_path / "Sintel.es.srt").write_text("")
    (tmp_path / "Sintel.en.srt").write_text("")
    assert find_subtitles(str(movie), "es") == str(tmp_path / "Sintel.es.srt")


def test_ignores_case_and_separator_style(tmp_path):
    movie = tmp_path / "My_Movie.mp4"
    movie.write_text("")
    (tmp_path / "my_movie_ZH.srt").write_text("")
    assert find_subtitles(str(movie), "zh") == str(tmp_path / "my_movie_ZH.srt")


def test_returns_none_when_nothing_matches(tmp_path):
    movie = tmp_path / "Sintel.mkv"
    movie.write_text("")
    assert find_subtitles(str(movie), "ja") is None


def test_deck_name_from_file_name():
    assert deck_name_from_media("C:/movies/El.Laberinto_del_Fauno.mkv") == \
        "Movies::El Laberinto del Fauno"


def test_youtube_deck_name():
    assert youtube_deck_name("tXWKjdfgCM4") == "Movies::YouTube tXWKjdfgCM4"


def test_youtube_deck_name_keeps_underscores():
    assert youtube_deck_name("a_b-c_d1234") == "Movies::YouTube a_b-c_d1234"


def test_escape_search_leaves_plain_text_alone():
    assert escape_search("Sintel.2010.720p.mkv") == "Sintel.2010.720p.mkv"


def test_escape_search_escapes_underscores_in_video_id():
    assert escape_search("youtube:a_b-c_d1234") == r"youtube:a\_b-c\_d1234"


def test_escape_search_escapes_each_special_character_once():
    assert escape_search('\\ " _ *') == r'\\ \" \_ \*'


def test_scene_names_use_two_digits_for_small_movies():
    assert scene_deck_name("Movies::X", 3, 40) == "Movies::X::Scene 03"


def test_scene_names_grow_for_long_movies():
    assert scene_deck_name("Movies::X", 3, 120) == "Movies::X::Scene 003"