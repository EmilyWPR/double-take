// Plays one line of a YouTube video at a time, and recovers when playback fails.
// Used by the Scene Player and by the "Watch the moment" window.
window.DTYouTube = (() => {
  const START_TIMEOUT = 8000;  // ms a line may take to start before we retry
  const RETRY_DELAY = 1000;    // ms between a failure and the next try
  const MAX_RETRIES = 3;       // per playLine request
  const HTML5_ERROR = 5;       // playback error; a new player may get past it

  // YouTube often sends a new player only about the first minute of a video, so a
  // jump past that stalls. Playing the start for a few seconds first sometimes helps.
  const DIRECT_LIMIT = 45;     // lines starting before this (in seconds) play right away
  const WARM_UP = 5000;        // ms a new player must have played before a later line

  let apiPromise = null;

  // Load YouTube's IFrame Player API once per page
  function loadApi() {
    if (window.YT?.Player) return Promise.resolve();
    apiPromise ??= new Promise((resolve, reject) => {
      window.onYouTubeIframeAPIReady = resolve;
      const script = document.createElement("script");
      script.src = "https://www.youtube.com/iframe_api";
      script.onerror = () => {
        apiPromise = null;  // probably offline: let the next try load it again
        script.remove();
        reject(new Error("The YouTube player couldn't be loaded"));
      };
      document.head.append(script);
    });
    return apiPromise;
  }

  // Errors that trying again can't fix. Returns null for all other codes.
  function permanentError(code) {
    if (code === 100) return "This video was removed or made private.";
    if (code === 101 || code === 150) {
      return "This video's owner doesn't allow it to play outside YouTube.";
    }
    if (code === 152 || code === 153) {
      return `YouTube rejected the player setup (error ${code}). Please report this on GitHub.`;
    }
    return null;
  }

  // A normal YouTube page that starts at the line, for when the player can't play it
  function watchUrl(videoId, seconds) {
    return `https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}&t=${Math.floor(seconds)}s`;
  }

  // Show a message in an element, with an "Open on YouTube" button if there's a url.
  // Anki opens the link in the user's browser.
  function showMessage(element, text, url) {
    element.textContent = text;
    if (!url) return;
    const link = document.createElement("a");
    link.className = "open-youtube";
    link.href = url;
    link.textContent = "Open on YouTube";
    link.addEventListener("click", () => link.blur());  // so Enter and Space don't click it again
    element.append(" ", link);
  }

  // onMessage(text, url) gets plain text to show next to (never on top of) the player,
  // or "" to clear it. url is a YouTube page to offer with it, or undefined.
  function create(container, videoId, pad, onMessage) {
    let player = null;
    let current = null;     // identifies the player whose events count
    let ready = false;
    let state = null;       // the player's latest YT.PlayerState
    let destroyed = false;
    let blocked = null;     // {message, removed} for a permanent error, once there is one
    let stuck = false;      // it failed to play a line; only a new player can recover
    let played = 0;         // ms this player has spent playing
    let lastCheck = null;   // when check() last saw it playing

    // The current line
    let line = null;        // {from, stopAt} in seconds, or null when there's nothing to play
    let retries = 0;
    let gaveUp = false;     // all retries failed
    let warmingUp = false;  // playing something else, muted, before jumping to the line
    let started = false;    // the line has begun playing
    let seekDone = false;   // false until the player reports a time before stopAt
    let lastTime = null;
    let startTimer = null;  // waiting for the line to start
    let retryTimer = null;  // waiting to try again

    function clearTimers() {
      clearTimeout(startTimer);
      clearTimeout(retryTimer);
      startTimer = retryTimer = null;
    }

    // ---------- The player ----------

    function ensurePlayer() {
      if (player) return;
      loadApi().then(() => {
        if (player || destroyed) return;
        const target = document.createElement("div");  // YouTube swaps this for its iframe
        container.replaceChildren(target);
        // Ignore late events from a player that has been replaced
        const mine = {};
        current = mine;
        const ifCurrent = (handler) => (event) => { if (current === mine) handler(event); };
        player = new YT.Player(target, {
          width: "100%",
          height: "100%",
          videoId,
          playerVars: { rel: 0, playsinline: 1, controls: 0, disablekb: 1, fs: 0 },
          events: {
            onReady: ifCurrent(onReady),
            onStateChange: ifCurrent(onStateChange),
            onError: ifCurrent(onError),
          },
        });
      }).catch((error) => console.log(String(error)));  // startTimer handles the retry
    }

    function removePlayer() {
      try {
        player?.destroy();
      } catch (error) {
        console.log(String(error));  // it may not have finished loading
      }
      container.replaceChildren();
      player = current = null;
      ready = false;
      state = null;
      stuck = false;
      warmingUp = false;
      played = 0;
      lastCheck = null;
    }

    function onReady() {
      ready = true;
      if (line && !gaveUp && !retryTimer) startLine();
    }

    function onStateChange(event) {
      state = event.data;
      if (warmingUp) {
        if (state === YT.PlayerState.ENDED) jumpToLine();
      } else if (state === YT.PlayerState.PLAYING) {
        lineStarted();
      }
    }

    function onError(event) {
      const message = permanentError(event.data);
      if (message) {
        const start = line ? line.from : 0;
        blocked = { message, removed: event.data === 100 };
        line = null;
        clearTimers();
        showBlocked(start);
      } else if (event.data === HTML5_ERROR && line && !gaveUp) {
        retry();
      }
      // Any other error leaves the line unstarted, so startTimer handles it
    }

    function showBlocked(start) {
      // A removed video isn't on YouTube either, so don't offer the button
      onMessage(blocked.message, blocked.removed ? undefined : watchUrl(videoId, start));
    }

    // ---------- Playing a line ----------

    function playLine(start, end) {
      clearTimers();  // forget the previous line, including its retries and stop time
      endWarmUp();
      line = null;
      const from = Math.max(0, start - pad);
      if (blocked) {
        showBlocked(from);
        return;
      }
      onMessage("");
      line = { from, stopAt: end + pad };
      retries = 0;
      gaveUp = false;
      startLine();
    }

    function startLine() {
      clearTimers();
      started = false;
      if (stuck) removePlayer();  // loading the video again in a stuck player doesn't help
      if (!ready) {
        startTimer = setTimeout(retry, START_TIMEOUT);
        ensurePlayer();  // onReady calls startLine again
      } else if (line.from > DIRECT_LIMIT && played < WARM_UP) {
        warmingUp = true;  // check() jumps to the line when it's done
        startTimer = setTimeout(retry, WARM_UP + START_TIMEOUT);
        if (retries === 0) {
          onMessage("Playing the start of the video first, so YouTube can jump to this line…",
                    watchUrl(videoId, line.from));
        }
        player.mute();
        player.playVideo();
      } else {
        jumpToLine();
      }
    }

    function endWarmUp() {
      if (!warmingUp) return;
      warmingUp = false;
      player.unMute();
    }

    function jumpToLine() {
      clearTimers();
      warmingUp = false;
      player.unMute();  // always, since YouTube may remember a replaced player's mute
      seekDone = false;
      lastTime = null;
      startTimer = setTimeout(retry, START_TIMEOUT);
      player.seekTo(line.from, true);
      player.playVideo();
    }

    function retry() {
      if (retryTimer) return;  // already waiting to try again
      clearTimers();
      stuck = true;
      if (retries >= MAX_RETRIES) {
        // Keep the line, so that if the video starts late it still stops at the end
        gaveUp = true;
        onMessage("YouTube couldn't play this line. Press Replay to try again.",
                  watchUrl(videoId, line.from));
        return;
      }
      retries += 1;
      onMessage("YouTube is having trouble with this line. Trying again…",
                watchUrl(videoId, line.from));
      retryTimer = setTimeout(startLine, RETRY_DELAY);
    }

    function lineStarted() {
      started = true;
      stuck = false;
      clearTimers();
      onMessage("");
    }

    // Runs about every 100 ms and pauses the video at the end of the line
    function check() {
      // Pausing while it's still buffering can leave the picture black, so wait for the next check
      const playing = ready && state === YT.PlayerState.PLAYING;
      const now = performance.now();
      if (playing && lastCheck !== null) played += now - lastCheck;
      lastCheck = playing ? now : null;
      if (!playing || !line || retryTimer) return;
      if (warmingUp) {
        if (played >= WARM_UP) jumpToLine();
        return;
      }
      const time = player.getCurrentTime();
      // A short seek may not cause a state change, so also notice when the line is moving
      if (!started && lastTime !== null && time > lastTime
          && time >= line.from - 1 && time < line.stopAt) {
        lineStarted();
      }
      lastTime = time;

      if (time < line.stopAt) {
        seekDone = true;
      } else if (seekDone) {  // otherwise it's still the old position, from before the seek
        player.pauseVideo();
        clearTimers();
        line = null;
      }
    }

    function stop() {
      clearTimers();
      endWarmUp();
      line = null;
      if (ready) player.pauseVideo();
    }

    function destroy() {
      stop();
      destroyed = true;
      clearInterval(interval);
      removePlayer();
    }

    const interval = setInterval(check, 100);
    ensurePlayer();
    return { playLine, stop, destroy };
  }

  return { create, showMessage };
})();
