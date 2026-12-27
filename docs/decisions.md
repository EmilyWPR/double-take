# Design decisions

## 2026-11: Video playback uses Qt Multimedia, not an HTML <video> element

**Tested:** Played Sintel.2010.720p.mkv (H.264, 5.1 audio) with QMediaPlayer and
QVideoWidget from Anki 26.09.3's debug console. Picture and sound both worked.

**Decision:** The Scene Player shows video in a QVideoWidget next to the web view.

**Why:** It plays the user's original file directly. An HTML <video> element would
need every movie converted to WebM, because Qt's built-in browser usually can't
play H.264, and would also need a local web server to deliver the file.

**Trade-off:** Subtitles appear below the video instead of on top of it, and
playback is controlled from Python instead of JavaScript.

**Gotcha:** QMediaPlayer loads asynchronously. Seeking before mediaStatusChanged
reports the media as loaded is silently ignored.

## 2026-12: YouTube links play through YouTube's embedded player

**Superseded (0.3.0):** playback moved to a browser companion tab;
see the next entry.

**Tested:** In Anki 26.09's debug console, both a plain embed iframe with
start/end parameters and a player created with the IFrame Player API
played inside an AnkiWebView.

**Decision:** A YouTube link can be the media for an import. Notes store
`youtube:<id>` in MediaFile. The Scene Player creates one IFrame API
player in #video-slot and controls it from JavaScript; "Watch the moment"
shows an embed iframe built by youtube.embed_url().

**Why:** Embedding is a use YouTube allows, so nothing is downloaded.

**Trade-offs:** No audio clips (cards don't play on phones), an internet
connection is needed, and lines stop working if a video is removed or its
embedding is turned off. Hide video isn't offered, since YouTube expects
the player to stay visible.

**Policy:** YouTube's API policies forbid covering or obscuring any part
of the player. The controls are hidden only with YouTube's own player
setting (controls: 0). Never hide the title or other player elements
with overlays or CSS.

**Gotcha:** The YouTube player loads asynchronously, like QMediaPlayer: a
line requested before onReady is kept as pending and played when the
player is ready. Pausing only counts while the state is PLAYING, so a
pause never lands while the player is buffering.

## 2026-12: YouTube plays in a browser companion tab

**Tested:** Inside Anki's web view, YouTube's embedded player usually
stalled when jumping past about the first minute of a video, often
ending in error 5; retries and fresh players rarely helped. The same
embedded player in Edge, on a page served from localhost, played later
lines reliably.

**Decision:** All YouTube playback happens in one browser tab. A small
server inside the add-on (companion.py) serves the page and sends it
commands with Server-Sent Events. The Scene Player and reviews send
"play" and "stop" messages; there is no YouTube player inside Anki.

**Security:** The server listens only on 127.0.0.1, starts when first
needed, and stops when the profile closes. Every request needs a random
token and a Host header of exactly `127.0.0.1:<port>` (against DNS
rebinding). Only a fixed list of files is served. Messages only go from
Anki to the page.

**Trade-offs:** Needs a browser tab, and one click per tab before
browsers allow sound. Anki can't bring the tab to the front, so the
browser works best beside Anki.

**Gotchas:** A message sent before the tab connects is kept as pending
and delivered when it connects. Pausing uses notify_browser(), which
never opens a tab.
