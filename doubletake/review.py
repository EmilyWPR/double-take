import html
import json

from anki.cards import Card
from aqt import gui_hooks, mw
from aqt.qt import QDialog, Qt, QVBoxLayout
from aqt.reviewer import Reviewer
from aqt.sound import av_player
from aqt.utils import restoreGeom, saveGeom, tooltip
from aqt.webview import AnkiWebView

from . import scene_player
from .media import PAD
from .movies import resolve_movie
from .notetype import NOTETYPE_NAME
from .video import ClipVideo
from .youtube import video_id_from_ref

ADDON = mw.addonManager.addonFromModule(__name__)

BUTTONS = """
<style>
  #doubletake-buttons { margin-top: 20px; display: flex; gap: 8px; justify-content: center; }
  #doubletake-buttons button { font-size: 14px; padding: 6px 14px; border-radius: 8px;
                               cursor: pointer; }
</style>
<div id="doubletake-buttons">
  <button onclick="pycmd('doubletake:watch')">Watch the moment</button>
  <button onclick="pycmd('doubletake:scene')">Open in Scene Player</button>
</div>
"""


def is_movie_card(card: Card) -> bool:
    return card.note_type()["name"] == NOTETYPE_NAME


YOUTUBE_PAGE = """
<style>
  html, body { margin: 0; height: 100%; overflow: hidden; background: #000; }
  body { display: flex; flex-direction: column; }
  #player { flex: 1; min-height: 0; }
  #player iframe { display: block; width: 100%; height: 100%; border: 0; }
  #message { padding: 8px 12px; color: #fb923c; text-align: center;
             font: 600 14px system-ui, sans-serif; }
  #message:empty { display: none; }
  .open-youtube { display: inline-block; margin: 4px; padding: 4px 10px; border-radius: 8px;
                  border: 1px solid currentColor; color: inherit; text-decoration: none; }
</style>
<div id="player"></div>
<div id="message" role="status"></div>
<script>
  let youtube = null;
  let currentId = null;

  function showMessage(text, url) {
    DTYouTube.showMessage(document.getElementById("message"), text, url);
  }

  function clearMoment() {
    youtube?.destroy();
    youtube = currentId = null;
    showMessage("");
  }

  function showMoment(videoId, start, end, pad) {
    if (videoId !== currentId) {   // only reload when the video changes
      clearMoment();
      currentId = videoId;
      youtube = DTYouTube.create(document.getElementById("player"), videoId, pad, showMessage);
    }
    youtube.playLine(start, end);
  }
</script>
"""


# ---------- The floating video windows ----------

class MomentWindow(QDialog):
    def __init__(self) -> None:
        super().__init__(mw)
        self.setWindowTitle("Double Take – Moment")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        # Don't steal keyboard focus, or Anki's review shortcuts (like Space) would stop working
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self.video = ClipVideo(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.video)

        self.movie_path: str | None = None
        self.resize(480, 270)
        restoreGeom(self, "doubletake_moment")  # reopen where the user last left it

    def play(self, path: str, start: float, end: float) -> None:
        if path != self.movie_path:   # only reload when the movie changes
            self.movie_path = path
            self.video.load(path)
        self.show()
        self.video.play_line(start, end)

    def closeEvent(self, event) -> None:
        saveGeom(self, "doubletake_moment")
        self.video.stop()
        super().closeEvent(event)


class YouTubeMomentWindow(QDialog):
    """Like MomentWindow, but plays the moment in YouTube's embedded player."""

    def __init__(self) -> None:
        super().__init__(mw)
        self.setWindowTitle("Double Take – Moment")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)  # see MomentWindow

        self.web = AnkiWebView(parent=self, title="doubletake_youtube_moment")
        self.web.setPlaybackRequiresGesture(False)   # let the video start by itself
        self.web.stdHtml(YOUTUBE_PAGE, js=[f"/_addons/{ADDON}/web/youtube.js"], context=self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.web)

        self.resize(480, 270)
        restoreGeom(self, "doubletake_youtube_moment")

    def play(self, video_id: str, start: float, end: float) -> None:
        self.show()
        self.web.eval(f"showMoment({json.dumps(video_id)}, {start}, {end}, {PAD});")

    def reject(self) -> None:
        """Runs when the window closes, including with Esc (which skips closeEvent)."""
        saveGeom(self, "doubletake_youtube_moment")
        self.web.eval("clearMoment();")   # closing only hides the page, so stop the video
        super().reject()


# At most one of these is open at a time
_window: MomentWindow | None = None
_youtube_window: YouTubeMomentWindow | None = None


def play_moment(card: Card) -> None:
    global _window, _youtube_window
    note = card.note()
    media = html.unescape(note["MediaFile"])
    start, end = float(note["Start"] or 0), float(note["End"] or 0)

    video_id = video_id_from_ref(media)
    if video_id:
        scene_player.close_player()
        if _window:
            _window.close()
        if _youtube_window is None:
            _youtube_window = YouTubeMomentWindow()
        av_player.stop_and_clear_queue()
        _youtube_window.play(video_id, start, end)
        return

    path = resolve_movie(media)
    if not path:
        tooltip("No movie file for this card.")
        return
    scene_player.close_player()
    if _youtube_window:
        _youtube_window.close()
    if _window is None:
        _window = MomentWindow()
    av_player.stop_and_clear_queue()  # don't play the audio clip and the movie at once
    _window.play(path, start, end)


def close_moment() -> None:
    for window in (_window, _youtube_window):
        if window:
            window.close()


def is_moment_open() -> bool:
    return any(window is not None and window.isVisible()
               for window in (_window, _youtube_window))


def open_scene_for(card: Card) -> None:
    # current_deck_id() gives the card's home deck, even when studying a filtered deck
    deck_name = mw.col.decks.name(card.current_deck_id())
    scene_player.open_scene_player(deck_name, start_note_id=card.nid)
    # open_scene_player closes the video window itself


# ---------- Hooks ----------

def add_buttons(text: str, card: Card, kind: str) -> str:
    """Filter: add our buttons to movie cards during review."""
    if kind.startswith("review") and is_movie_card(card):
        return text + BUTTONS
    return text   # filters must always return something


def on_js_message(handled: tuple[bool, object], message: str, context: object):
    """Filter: handle pycmd() messages from the review screen."""
    if not message.startswith("doubletake:") or not isinstance(context, Reviewer):
        return handled   # not ours: pass it along unchanged
    if context.card is None:
        return (True, None)

    action = message.split(":", 1)[1]
    if action == "watch":
        play_moment(context.card)
    elif action == "scene":
        open_scene_for(context.card)
    return (True, None)   # True means "handled, don't pass it on"


def on_show_question(card: Card) -> None:
    """Hook: whichever viewer is open follows the review."""
    if not is_movie_card(card):
        return

    # 1. Scene Player open: it's the active viewer
    if scene_player.is_open():
        if scene_player._player.has_note(card.nid):
            av_player.stop_and_clear_queue()
            scene_player._player.go_to_note(card.nid)
        return   # never open the video window on top of the Scene Player

    # 2. Video window open, or autoplay turned on: play this card's moment
    config = mw.addonManager.getConfig(ADDON) or {}
    if is_moment_open() or config.get("review_video_autoplay"):
        play_moment(card)


def setup_review_hooks() -> None:
    gui_hooks.card_will_show.append(add_buttons)
    gui_hooks.webview_did_receive_js_message.append(on_js_message)
    gui_hooks.reviewer_did_show_question.append(on_show_question)
    gui_hooks.reviewer_will_end.append(close_moment)