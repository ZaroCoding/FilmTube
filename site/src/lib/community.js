// What members change about the list: videos they added and videos hidden by vote.
import { votingLine } from './watch.js';

/** The 11-character id from any usual YouTube link, or null. */
export function videoId(link) {
  const text = String(link ?? '').trim();
  const found = text.match(/^(?:https?:\/\/)?(?:www\.|m\.|music\.)?(?:youtu\.be\/|youtube(?:-nocookie)?\.com\/(?:shorts\/|embed\/|live\/|watch\?(?:[^#\s]*&)?v=))([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])/);
  return found ? found[1] : null;
}

const asCard = (row) => ({
  id: row.id, title: row.title, channel: row.channel, track: row.topic, level: '',
  min: row.duration_sec ? Math.round(row.duration_sec / 60) : null,
  views: 0, date: (row.added_at ?? '').slice(0, 10), added: true,
});

/** Videos members voted in, newest first. Empty if they cannot be read. */
export async function addedVideos(db) {
  if (!db) return [];
  try {
    const { data } = await db.from('videos').select('id,title,channel,topic,duration_sec,added_at')
      .not('added_by', 'is', null).eq('hidden', false).order('added_at', { ascending: false });
    return (data ?? []).map(asCard);
  } catch {
    return [];
  }
}

/** The launch list plus members' additions, for grids, search and saved pages. */
export async function allVideos(db) {
  const [launch, added] = await Promise.all([fetch('/videos-index.json').then((r) => r.json()), addedVideos(db)]);
  const have = new Set(launch.map((v) => v.id));
  return [...launch, ...added.filter((v) => !have.has(v.id))];
}

/** Take videos hidden by vote off every grid and "up next" list. */
export async function applyHidden(db) {
  if (!db) return;
  const draw = (ids) => {
    const style = document.getElementById('hidden-videos') ?? document.head.appendChild(Object.assign(document.createElement('style'), { id: 'hidden-videos' }));
    style.textContent = ids.filter((id) => /^[A-Za-z0-9_-]{11}$/.test(id))
      .map((id) => `[data-card="${id}"], .next[href="/watch/${id}/"] { display: none !important }`).join('\n');
  };
  try {
    draw(JSON.parse(localStorage.getItem('filmtube:hidden') ?? '[]')); // last known, at once
    const { data, error } = await db.from('videos').select('id').eq('hidden', true);
    if (error || !data.length && !localStorage.getItem('filmtube:hidden')) return;
    const ids = data.map((v) => v.id);
    localStorage.setItem('filmtube:hidden', JSON.stringify(ids));
    draw(ids);
  } catch { /* offline: keep what we had */ }
}

/** "Ask to remove" on a video page. */
export async function mountRemoval(db, button, message, id) {
  if (!db) return;
  const { data: { session } } = await db.auth.getSession();
  if (!session) return;
  const [video, mine, moderator] = await Promise.all([
    db.from('videos').select('hidden').eq('id', id).maybeSingle(),
    db.from('removal_requests').select('video_id').eq('video_id', id).eq('user_id', session.user.id),
    db.rpc('is_moderator'),
  ]);
  if (video.error || !video.data) return;
  if (video.data.hidden) {
    message.textContent = 'Members voted to hide this video.';
    if (!moderator.data) return;
    button.textContent = 'Restore video';
    button.hidden = false;
    button.onclick = async () => {
      const { error } = await db.rpc('restore_video', { video: id });
      if (!error) location.reload();
    };
    return;
  }
  button.hidden = false;
  if (mine.data?.length) {
    button.disabled = true;
    button.textContent = 'Removal requested';
    return;
  }
  button.onclick = async () => {
    const status = (await db.rpc('voting_status')).data?.[0];
    if (!status?.can_vote) return void (message.textContent = votingLine(status));
    if (!confirm('Ask to remove this video? It is hidden once enough members ask.')) return;
    const { error } = await db.from('removal_requests').insert({ video_id: id });
    if (error) return void (message.textContent = 'Could not send that. Please try again.');
    button.disabled = true;
    button.textContent = 'Removal requested';
  };
}
