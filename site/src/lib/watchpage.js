// Everything a video page does, for both launch videos and members' additions.
import { esc } from './card.js';
import { visited, read, createList, changeList, markSeen, paint } from './store.js';
import { db } from './supabase.js';
import { watchPlayer, votingLine } from './watch.js';
import { mountPosts } from './posts.js';
import { mountRemoval } from './community.js';

export function setUpWatchPage(id) {
  const el = (name) => document.getElementById(name);
  visited(id);
  paint();
  mountPosts(db, el('posts'), id);
  mountRemoval(db, el('remove'), el('removed'), id);

  watchPlayer(db, document.querySelector('.player iframe'), id, async (justNow) => {
    if (justNow) {
      markSeen(id);
      paint();
      document.dispatchEvent(new Event('filmtube:changed'));
    }
    el('progress').textContent = 'Counted as watched.';
    const { data } = await db.rpc('voting_status');
    el('progress').textContent = `Counted as watched. ${votingLine(data?.[0])}`;
  });

  const select = el('add-to');
  const fill = () => {
    select.innerHTML = '<option value="">Add to list…</option>'
      + read().lists.map((l) => `<option value="${esc(l.key)}">${l.ids.includes(id) ? '✓ ' : ''}${esc(l.name)}</option>`).join('')
      + '<option value="new">＋ New list…</option>';
  };
  fill();
  document.addEventListener('filmtube:changed', fill);
  select.addEventListener('change', () => {
    let key = select.value;
    if (key === 'new') {
      const name = prompt('Name your new list')?.trim();
      key = name ? createList(name) : '';
    }
    if (key) {
      changeList(key, (l) => ({ ids: l.ids.includes(id) ? l.ids : [...l.ids, id] }));
      el('added').textContent = `Added to “${read().lists.find((l) => l.key === key).name}”.`;
    }
    fill();
  });
}
