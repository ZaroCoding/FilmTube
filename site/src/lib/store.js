// Likes, watched, watch later and history, kept on this device until sign-in exists.
const KEY = 'filmtube';
const EMPTY = { like: [], dislike: [], later: [], seen: [], history: [], lists: [] };

export function read() {
  try {
    return { ...EMPTY, ...JSON.parse(localStorage.getItem(KEY) || '{}') };
  } catch {
    return { ...EMPTY };
  }
}

function write(state) {
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
  } catch {
    // private browsing or full storage: the page still works, nothing is kept
  }
}

export function toggle(list, id) {
  const state = read();
  state[list] = state[list].includes(id) ? state[list].filter((x) => x !== id) : [id, ...state[list]];
  if (list === 'like') state.dislike = state.dislike.filter((x) => x !== id);
  if (list === 'dislike') state.like = state.like.filter((x) => x !== id);
  write(state);
}

export function visited(id) {
  const state = read();
  state.history = [id, ...state.history.filter((x) => x !== id)].slice(0, 200);
  write(state);
}

/** Your own lists: [{ key, name, ids }]. */
export function createList(name, firstId) {
  const state = read();
  const key = Date.now().toString(36);
  state.lists = [...state.lists, { key, name: name.trim().slice(0, 60), ids: firstId ? [firstId] : [] }];
  write(state);
  return key;
}

export function changeList(key, change) {
  const state = read();
  state.lists = state.lists.map((l) => (l.key === key ? { ...l, ...change(l) } : l));
  write(state);
}

export function deleteList(key) {
  const state = read();
  state.lists = state.lists.filter((l) => l.key !== key);
  write(state);
}

/** Show the saved state on every button, card and progress bar on the page. */
export function paint(root = document) {
  const state = read();
  root.querySelectorAll('[data-act][data-id]').forEach((b) => b.setAttribute('aria-pressed', state[b.dataset.act].includes(b.dataset.id)));
  root.querySelectorAll('[data-card]').forEach((c) => c.classList.toggle('seen', state.seen.includes(c.dataset.card)));
  root.querySelectorAll('[data-progress]').forEach((p) => {
    const ids = p.dataset.progress.split(' ').filter(Boolean);
    const done = ids.filter((id) => state.seen.includes(id)).length;
    p.querySelector('[data-count]').textContent = `${done} of ${ids.length} watched`;
    const bar = p.querySelector('.bar i');
    if (bar) bar.style.width = `${ids.length ? (100 * done) / ids.length : 0}%`;
  });
}
