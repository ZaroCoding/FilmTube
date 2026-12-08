// Counts how much of a video was really played and reports it to the database, which decides
// when it counts as watched (80%). Skipping ahead and replaying the same part add nothing.
const SEND_EVERY = 20_000; // while playing
const MOST = 60; // the database accepts at most this many seconds at a time

/** `send(seconds)` resolves to true / false (counted as watched yet?) or null if it failed. */
export function makeCounter(send, onDone, now = () => Date.now()) {
  const covered = new Set(); // whole seconds of the video already counted
  let pending = 0;
  let last = null; // { at: position in the video, when: clock time }
  let sentAt = null;
  let busy = false;
  let done = false;

  async function flush() {
    if (busy || done) return;
    busy = true;
    const seconds = Math.min(MOST, pending);
    sentAt = now();
    const result = await send(seconds);
    busy = false;
    if (result === null) return; // offline or refused: keep the seconds for next time
    pending -= seconds;
    if (result) {
      done = true;
      onDone(seconds > 0); // false: it had already been counted on an earlier visit
    }
  }

  /** Call about once a second with the player's position and whether it is playing. */
  function tick(position, playing) {
    if (done) return;
    if (!playing) {
      if (last) {
        last = null;
        return flush(); // paused or ended
      }
      return;
    }
    const when = now();
    if (last) {
      const moved = position - last.at;
      // further than double speed allows means the viewer jumped
      if (moved > 0 && moved <= ((when - last.when) / 1000) * 2 + 1.5) {
        for (let s = Math.floor(last.at); s < Math.floor(position); s++) {
          if (!covered.has(s)) {
            covered.add(s);
            pending++;
          }
        }
      }
    }
    last = { at: position, when };
    // the first call, with nothing yet, starts the database's clock
    if (sentAt === null || when - sentAt >= SEND_EVERY) return flush();
  }

  return { tick, flush };
}

/** "2 of 5 videos towards your vote", from the database's voting_status(). */
export function votingLine(status, now = Date.now()) {
  if (!status) return '';
  if (status.can_vote) return 'You can vote on videos.';
  const days = Math.ceil((new Date(status.joined_at).getTime() + status.days_needed * 86_400_000 - now) / 86_400_000);
  const parts = [`${Math.min(Number(status.watched), status.watches_needed)} of ${status.watches_needed} videos watched`];
  if (days > 0) parts.push(`${days} ${days === 1 ? 'day' : 'days'} to go`);
  return `Voting unlocks later: ${parts.join(', ')}.`;
}

/** The watch page: attach to the YouTube player already on the page. */
export function watchPlayer(db, iframe, videoId, onDone) {
  if (!db) return;
  let player;
  const counter = makeCounter(async (seconds) => {
    try {
      const length = Math.round(player.getDuration()) || null;
      const { data, error } = await db.rpc('ping_watch', { video: videoId, seconds, length_sec: length });
      return error ? null : data;
    } catch {
      return null;
    }
  }, onDone);

  const attach = () => {
    player = new window.YT.Player(iframe, { host: 'https://www.youtube-nocookie.com' });
    setInterval(() => {
      if (player.getPlayerState) counter.tick(player.getCurrentTime(), player.getPlayerState() === 1);
    }, 1000);
    document.addEventListener('visibilitychange', () => document.visibilityState === 'hidden' && counter.flush());
  };
  if (window.YT?.Player) return attach();
  window.onYouTubeIframeAPIReady = attach;
  const script = document.createElement('script');
  script.src = 'https://www.youtube.com/iframe_api';
  document.head.append(script);
}
