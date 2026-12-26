// Plays one line of a YouTube video at a time, and recovers when playback fails.
// Used by the Scene Player and by the "Watch the moment" window.
window.DTYouTube = (() => {
  const START_TIMEOUT = 8000;  // ms a line may take to start before we retry
  const RETRY_DELAY = 1000;    // ms between a failure and the next try
  const MAX_RETRIES = 3;       // per playLine request
  const HTML5_ERROR = 5;       // playback error; playing the line again usually works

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

  // onMessage(text) gets plain text to show next to (never on top of) the player,
  // or "" to clear it
  function create(container, videoId, pad, onMessage) {
    let player = null;
    let ready = false;
    let state = null;       // the player's latest YT.PlayerState
    let destroyed = false;
    let blocked = null;     // message for a permanent error, once there is one

    // The current line
    let line = null;        // {from, stopAt} in seconds, or null when there's nothing to play
    let retries = 0;
    let gaveUp = false;     // all retries failed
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
        player = new YT.Player(target, {
          width: "100%",
          height: "100%",
          videoId,
          playerVars: { rel: 0, playsinline: 1, controls: 0, disablekb: 1, fs: 0 },
          events: { onReady, onStateChange, onError },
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
      player = null;
      ready = false;
      state = null;
    }

    function onReady() {
      ready = true;
      if (line && !gaveUp && !retryTimer) startLine(false);
    }

    function onStateChange(event) {
      state = event.data;
      if (state === YT.PlayerState.PLAYING) lineStarted();
    }

    function onError(event) {
      const message = permanentError(event.data);
      if (message) {
        blocked = message;
        line = null;
        clearTimers();
        onMessage(message);
      } else if (event.data === HTML5_ERROR && line && !gaveUp) {
        retry();
      }
      // Any other error leaves the line unstarted, so startTimer handles it
    }

    // ---------- Playing a line ----------

    function playLine(start, end) {
      clearTimers();  // forget the previous line, including its retries and stop time
      line = null;
      if (blocked) {
        onMessage(blocked);
        return;
      }
      if (gaveUp && !ready) removePlayer();  // it never finished loading, so start over
      line = { from: Math.max(0, start - pad), stopAt: end + pad };
      retries = 0;
      gaveUp = false;
      startLine(false);
    }

    // reload is true for retries: a player that failed needs the video loaded again
    function startLine(reload) {
      clearTimers();
      started = false;
      seekDone = false;
      lastTime = null;
      startTimer = setTimeout(retry, START_TIMEOUT);
      if (!ready) {
        ensurePlayer();  // onReady plays the line
      } else if (reload) {
        player.loadVideoById({ videoId, startSeconds: line.from });
      } else {
        player.seekTo(line.from, true);
        player.playVideo();
      }
    }

    function retry() {
      if (retryTimer) return;  // already waiting to try again
      clearTimers();
      if (retries >= MAX_RETRIES) {
        // Keep the line, so that if the video starts late it still stops at the end
        gaveUp = true;
        onMessage("YouTube couldn't play this line. Press Replay to try again.");
        return;
      }
      retries += 1;
      retryTimer = setTimeout(() => startLine(true), RETRY_DELAY);
    }

    function lineStarted() {
      started = true;
      clearTimers();
      onMessage("");
    }

    // Runs about every 100 ms and pauses the video at the end of the line
    function check() {
      // Pausing while it's still buffering can leave the picture black, so wait for the next check
      if (!line || retryTimer || !ready || state !== YT.PlayerState.PLAYING) return;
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

  return { create };
})();
