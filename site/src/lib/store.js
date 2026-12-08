// Likes, dislikes, watched, watch later, history and own lists.
// This browser keeps the copy shown on screen (instant). When a member is signed in, every change is
// also written down as a small "to send" note, which sync.js sends to their account.
const KEY = 'filmtube';
const META = 'filmtube:sync'; // { owner: user id the copy belongs to, queue: changes not yet sent, ids: list key -> database id, pulledAt }
const EMPTY = { like: [], dislike: [], later: [], seen: [], history: [], lists: [] };
export const HISTORY_SIZE = 200;

const load = (key, fallback) => {
  try {
    return { ...fallback, ...JSON.parse(localStorage.getItem(key) || '{}') };
  } catch {
    return { ...fallback };
  }
};
const save = (key, value) => {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // private browsing or full storage: the page still works, nothing is kept
  }
};

export const read = () => load(KEY, EMPTY);
export const blank = () => structuredClone(EMPTY);
export const readMeta = () => load(META, { owner: null, queue: [], ids: {}, pulledAt: 0, seq: 0 });
export const writeMeta = (meta) => save(META, meta);

/** Replace the on-screen copy without recording changes (used for what came from the account). */
export function replace(state) {
  save(KEY, { ...EMPTY, ...state });
}

/** Forget this browser's copy and sync notes (sign-out). */
export function forget() {
  try {
    localStorage.removeItem(KEY);
    localStorage.removeItem(META);
  } catch { /* storage blocked */ }
}

// ---------------------------------------------------------------- changes to send
// One note per thing (a video's reaction, a save, a list...). A newer note replaces an older one about
// the same thing, so the queue never grows past what actually changed.
export const opKey = (op) => [op.t, op.k ?? '', op.key ?? '', op.v ?? ''].join('|');

/** The notes that turn `before` into `after`. */
export function diff(before, after) {
  const ops = [];
  const reaction = (s, id) => (s.like.includes(id) ? 'like' : s.dislike.includes(id) ? 'dislike' : null);
  const reacted = new Set([...before.like, ...before.dislike, ...after.like, ...after.dislike]);
  // oldest first, so applying the notes in order rebuilds newest-first lists
  for (const id of [...reacted].reverse()) {
    const kind = reaction(after, id);
    if (kind !== reaction(before, id)) ops.push({ t: 'react', v: id, k: kind });
  }
  for (const k of ['later', 'seen']) {
    for (const id of [...after[k]].reverse()) if (!before[k].includes(id)) ops.push({ t: 'save', k, v: id, on: true });
    for (const id of before[k]) if (!after[k].includes(id)) ops.push({ t: 'save', k, v: id, on: false });
  }
  const now = Date.now();
  const visits = [];
  after.history.forEach((id, i) => {
    const was = before.history.indexOf(id);
    if (was === -1 || (i === 0 && was !== 0)) visits.unshift({ t: 'visit', v: id, at: now - i });
  });
  ops.push(...visits);
  const old = new Map(before.lists.map((l) => [l.key, l]));
  for (const l of after.lists) {
    const was = old.get(l.key);
    if (!was || was.name !== l.name) ops.push({ t: 'list', key: l.key, name: l.name });
    for (const id of l.ids) if (!was?.ids.includes(id)) ops.push({ t: 'item', key: l.key, v: id, on: true });
    for (const id of was?.ids ?? []) if (!l.ids.includes(id)) ops.push({ t: 'item', key: l.key, v: id, on: false });
    old.delete(l.key);
  }
  for (const key of old.keys()) ops.push({ t: 'unlist', key });
  return ops;
}

/** Add notes to the queue, replacing older notes about the same thing. */
export function enqueue(meta, ops) {
  for (const op of ops) {
    const id = opKey(op);
    meta.queue = meta.queue.filter((q) => opKey(q) !== id
      // a deleted list takes its pending name and videos with it
      && !(op.t === 'unlist' && q.key === op.key && q.t !== 'unlist'));
    meta.queue.push({ ...op, n: (meta.seq = (meta.seq || 0) + 1) });
  }
  return meta;
}

/** Apply one note to a copy of the state (used to lay unsent changes over what the account holds). */
export function apply(state, op) {
  const front = (list, id) => [id, ...list.filter((x) => x !== id)];
  const without = (list, id) => list.filter((x) => x !== id);
  if (op.t === 'react') {
    state.like = without(state.like, op.v);
    state.dislike = without(state.dislike, op.v);
    if (op.k) state[op.k] = front(state[op.k], op.v);
  } else if (op.t === 'save') {
    state[op.k] = op.on ? (state[op.k].includes(op.v) ? state[op.k] : [op.v, ...state[op.k]]) : without(state[op.k], op.v);
  } else if (op.t === 'visit') {
    state.history = front(state.history, op.v).slice(0, HISTORY_SIZE);
  } else if (op.t === 'list') {
    state.lists = state.lists.some((l) => l.key === op.key)
      ? state.lists.map((l) => (l.key === op.key ? { ...l, name: op.name } : l))
      : [...state.lists, { key: op.key, name: op.name, ids: [] }];
  } else if (op.t === 'unlist') {
    state.lists = state.lists.filter((l) => l.key !== op.key);
  } else if (op.t === 'item') {
    state.lists = state.lists.map((l) => (l.key !== op.key ? l
      : { ...l, ids: op.on ? (l.ids.includes(op.v) ? l.ids : [...l.ids, op.v]) : without(l.ids, op.v) }));
  }
  return state;
}

let notify = () => {};
/** sync.js listens here to send changes soon after they happen. */
export function onQueued(fn) {
  notify = fn;
}

function write(state) {
  const before = read();
  save(KEY, state);
  const meta = readMeta();
  if (!meta.owner) return; // not signed in: kept on this device, merged into the account at first sign-in
  const ops = diff(before, state);
  if (!ops.length) return;
  writeMeta(enqueue(meta, ops));
  notify();
}

// ---------------------------------------------------------------- what pages call
export function toggle(list, id) {
  const state = read();
  state[list] = state[list].includes(id) ? state[list].filter((x) => x !== id) : [id, ...state[list]];
  if (list === 'like') state.dislike = state.dislike.filter((x) => x !== id);
  if (list === 'dislike') state.like = state.like.filter((x) => x !== id);
  write(state);
}

export function visited(id) {
  const state = read();
  state.history = [id, ...state.history.filter((x) => x !== id)].slice(0, HISTORY_SIZE);
  write(state);
}

/** Tick "watched" (never unticks): used when the player has counted the video. */
export function markSeen(id) {
  const state = read();
  if (state.seen.includes(id)) return;
  state.seen = [id, ...state.seen];
  write(state);
}

/** Your own lists: [{ key, name, ids }]. */
export function createList(name, firstId) {
  const state = read();
  const key = Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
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
