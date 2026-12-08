// Keeps a member's likes, saves, history and own lists in their account, so they follow them across devices.
// The browser's copy (store.js) stays the one shown on screen, so nothing waits for the network:
//   1. every change is queued and sent a moment later (kept and retried if the send fails),
//   2. on page load, at most once a minute, the account is read back and laid over the browser's copy,
//      with changes not yet sent laid on top, so nothing deleted comes back and nothing new is lost.
// The copy belongs to one account: another person signing in on the same browser never sees or receives it.
import { read, readMeta, writeMeta, replace, forget, blank, diff, enqueue, apply, onQueued, paint, HISTORY_SIZE } from './store.js';

const UNSENT = 'filmtube:unsent:'; // + user id: changes a signed-out person had not sent yet, kept for their next sign-in
const FRESH_MS = 60_000; // read the account again only after this long
const PAGE = 1000; // Supabase returns at most 1000 rows per request
const CHUNK = 100; // video ids per delete request, keeps addresses short

const iso = (ms) => new Date(ms).toISOString();
const chunks = (list, size) => Array.from({ length: Math.ceil(list.length / size) }, (_, i) => list.slice(i * size, (i + 1) * size));
// bad data or a video no longer on FilmTube: retrying will never work, so the change is dropped
const permanent = (error) => /^2[23]/.test(error?.code ?? '');

export function makeSync(db) {
  let started = false;
  let timer;
  const hasWindow = typeof window !== 'undefined';

  // one tab at a time sends and reads, so two tabs never undo each other
  const locked = (fn) => (globalThis.navigator?.locks ? navigator.locks.request('filmtube-sync', fn) : fn());

  function changed() {
    if (typeof document === 'undefined') return;
    paint();
    document.dispatchEvent(new Event('filmtube:changed'));
  }

  // ------------------------------------------------------------ whose copy is this
  function putAside(meta) {
    if (!meta.owner || !meta.queue.length) return;
    try {
      const old = JSON.parse(localStorage.getItem(UNSENT + meta.owner) || 'null') ?? { queue: [], ids: {} };
      const kept = enqueue({ queue: old.queue, seq: 0 }, [...meta.queue]);
      localStorage.setItem(UNSENT + meta.owner, JSON.stringify({ queue: kept.queue, ids: { ...old.ids, ...meta.ids } }));
    } catch { /* storage blocked: nothing was kept anyway */ }
  }

  function takeAside(user) {
    try {
      const kept = JSON.parse(localStorage.getItem(UNSENT + user) || 'null');
      localStorage.removeItem(UNSENT + user);
      return kept;
    } catch {
      return null;
    }
  }

  /** The person left: keep their unsent changes aside, clear the screen copy. */
  function leave() {
    const meta = readMeta();
    putAside(meta);
    const had = meta.owner || JSON.stringify(read()) !== JSON.stringify(blank());
    forget();
    if (had) changed();
  }

  /** Make the browser's copy belong to `user`. Returns false when they cannot sync (not registered, blocked, offline). */
  async function adopt(user) {
    let meta = readMeta();
    if (meta.owner === user) return true;
    if (meta.owner) leave(); // someone else's copy: never show it to, or merge it into, this account
    const { data, error } = await db.rpc('is_member');
    if (error || !data) return false;
    meta = readMeta();
    if (meta.owner === user) return true;
    // first sync on this browser: what was saved while signed out goes into the account
    const fresh = { owner: user, queue: [], ids: {}, pulledAt: 0, seq: 0 };
    const kept = takeAside(user);
    if (kept) {
      fresh.ids = kept.ids;
      enqueue(fresh, kept.queue);
    }
    enqueue(fresh, diff(blank(), read()));
    writeMeta(fresh);
    return true;
  }

  // ------------------------------------------------------------ sending
  /** Send the queue. Returns false if something must wait (offline, server trouble). */
  async function flush() {
    const meta = readMeta();
    if (!meta.owner || !meta.queue.length) return true;
    const queue = meta.queue;
    const ids = { ...meta.ids };
    const done = new Set();
    const commit = () => {
      const now = readMeta();
      if (now.owner !== meta.owner) return;
      now.queue = now.queue.filter((op) => !done.has(op.n));
      now.ids = ids;
      writeMeta(now);
    };
    // send ops together; if the database refuses the group for good, try them one by one and drop only the bad ones
    const send = async (ops, request) => {
      if (!ops.length) return true;
      const { error } = await request(ops);
      if (!error) {
        ops.forEach((op) => done.add(op.n));
        return true;
      }
      if (!permanent(error)) return false;
      if (ops.length === 1) {
        done.add(ops[0].n);
        console.warn('FilmTube: a change could not be saved to your account and was dropped', ops[0], error.message);
        return true;
      }
      for (const op of ops) if (!(await send([op], request))) return false;
      return true;
    };
    const of = (t) => queue.filter((op) => op.t === t);
    const vids = (ops) => ops.map((op) => op.v);

    const steps = [
      // own lists first, so their videos know where to go
      async () => {
        for (const op of queue.filter((o) => o.t === 'list' || o.t === 'unlist')) {
          const id = ids[op.key];
          if (op.t === 'unlist') {
            if (id !== undefined && !(await send([op], () => db.from('lists').delete().eq('id', id)))) return false;
            done.add(op.n);
            delete ids[op.key];
          } else if (id !== undefined) {
            if (!(await send([op], () => db.from('lists').update({ name: op.name }).eq('id', id)))) return false;
          } else {
            const { data, error } = await db.from('lists').insert({ name: op.name }).select('id').single();
            if (error && !permanent(error)) return false;
            done.add(op.n);
            if (data) ids[op.key] = data.id;
            commit(); // remember the new list at once, so it is never created twice
          }
        }
        return true;
      },
      // likes and dislikes: clear the video's old reaction, then store the new one
      async () => {
        const ops = of('react');
        for (const part of chunks(vids(ops), CHUNK)) {
          if ((await db.from('reactions').delete().in('video_id', part)).error) return false;
        }
        ops.filter((op) => !op.k).forEach((op) => done.add(op.n));
        return send(ops.filter((op) => op.k), (some) => db.from('reactions').insert(some.map((op) => ({ video_id: op.v, kind: op.k }))));
      },
      async () => send(of('save').filter((op) => op.on), (some) => db.from('saves')
        .upsert(some.map((op) => ({ video_id: op.v, kind: op.k })), { onConflict: 'user_id,video_id,kind', ignoreDuplicates: true })),
      async () => {
        for (const kind of ['later', 'seen']) {
          const ops = of('save').filter((op) => !op.on && op.k === kind);
          for (const part of chunks(ops, CHUNK)) {
            if (!(await send(part, (some) => db.from('saves').delete().eq('kind', kind).in('video_id', vids(some))))) return false;
          }
        }
        return true;
      },
      async () => send(of('visit'), (some) => db.from('history')
        .upsert(some.map((op) => ({ video_id: op.v, visited_at: iso(op.at) })), { onConflict: 'user_id,video_id' })),
      // videos in own lists
      async () => {
        const waiting = new Set(queue.filter((op) => op.t === 'list' && !done.has(op.n)).map((op) => op.key));
        const ready = [];
        for (const op of of('item')) {
          if (ids[op.key] !== undefined) ready.push(op);
          else if (!waiting.has(op.key)) done.add(op.n); // its list is gone
        }
        if (!(await send(ready.filter((op) => op.on), (some) => db.from('list_items')
          .upsert(some.map((op) => ({ list_id: ids[op.key], video_id: op.v })), { onConflict: 'list_id,video_id', ignoreDuplicates: true })))) return false;
        for (const key of new Set(ready.filter((op) => !op.on).map((op) => op.key))) {
          const ops = ready.filter((op) => !op.on && op.key === key);
          for (const part of chunks(ops, CHUNK)) {
            if (!(await send(part, (some) => db.from('list_items').delete().eq('list_id', ids[key]).in('video_id', vids(some))))) return false;
          }
        }
        return true;
      },
    ];
    let ok = true;
    try {
      for (const step of steps) if (!(ok = await step())) break;
    } catch {
      ok = false; // offline: fetch itself failed
    }
    commit();
    return ok;
  }

  // ------------------------------------------------------------ reading back
  async function every(build) {
    const rows = [];
    for (let from = 0; ; from += PAGE) {
      const { data, error } = await build().range(from, from + PAGE - 1);
      if (error) return null;
      rows.push(...data);
      if (data.length < PAGE) return rows;
    }
  }

  async function pull(user) {
    const safe = (p) => p.then((r) => r, () => null);
    const [reactions, saves, history, lists] = await Promise.all([
      safe(every(() => db.from('reactions').select('video_id,kind,reacted_at').eq('user_id', user).order('reacted_at', { ascending: false }).order('video_id'))),
      safe(every(() => db.from('saves').select('video_id,kind,saved_at').eq('user_id', user).order('saved_at', { ascending: false }).order('video_id'))),
      safe(db.from('history').select('video_id,visited_at').eq('user_id', user).order('visited_at', { ascending: false }).limit(HISTORY_SIZE)
        .then(({ data, error }) => (error ? null : data))),
      safe(db.from('lists').select('id,name,list_items(video_id,added_at)').eq('owner', user).order('id')
        .then(({ data, error }) => (error ? null : data))),
    ]);
    if (!reactions && !saves && !history && !lists) return false; // offline: try again later

    const local = read();
    const meta = readMeta();
    if (meta.owner !== user) return false; // signed out meanwhile

    // by time (newest first unless `oldestFirst`); equal times (saved together) keep this browser's order
    const ordered = (rows, time, mine, oldestFirst = false) => {
      const at = new Map(mine.map((id, i) => [id, i]));
      const pos = (id) => at.get(id) ?? 1e9;
      const later = oldestFirst ? -1 : 1;
      return [...rows].sort((a, b) => (a[time] === b[time] ? pos(a.video_id) - pos(b.video_id) : a[time] < b[time] ? later : -later)).map((r) => r.video_id);
    };
    const snap = blank();
    for (const k of ['like', 'dislike']) snap[k] = reactions ? ordered(reactions.filter((r) => r.kind === k), 'reacted_at', local[k]) : local[k];
    for (const k of ['later', 'seen']) snap[k] = saves ? ordered(saves.filter((r) => r.kind === k), 'saved_at', local[k]) : local[k];
    snap.history = history ? history.map((r) => r.video_id) : local.history;

    let queue = meta.queue;
    const ids = { ...meta.ids };
    if (lists) {
      const keyOf = new Map(Object.entries(ids).map(([key, id]) => [id, key]));
      const there = new Set(lists.map((l) => l.id));
      // a list deleted on another device: forget it and anything still waiting to go into it
      const gone = Object.keys(ids).filter((key) => !there.has(ids[key]));
      gone.forEach((key) => delete ids[key]);
      queue = queue.filter((op) => !gone.includes(op.key));
      snap.lists = lists.map((l) => {
        const key = keyOf.get(l.id) ?? `s${l.id}`;
        ids[key] = l.id;
        const mine = local.lists.find((x) => x.key === key)?.ids ?? [];
        return { key, name: l.name, ids: ordered(l.list_items ?? [], 'added_at', mine, true) };
      });
    } else {
      snap.lists = local.lists;
    }
    for (const op of queue) apply(snap, op); // changes not sent yet stay

    writeMeta({ ...meta, queue, ids, pulledAt: Date.now() });
    if (JSON.stringify(snap) !== JSON.stringify(local)) {
      replace(snap);
      changed();
    }
    return true;
  }

  // ------------------------------------------------------------ when
  /** One round: check who is signed in, send what is waiting, read the account if it is stale. */
  function cycle(wantPull) {
    return locked(async () => {
      try {
        const { data, error } = await db.auth.getSession();
        if (error) return; // e.g. offline while renewing the sign-in: leave everything as it is
        if (!data.session) return readMeta().owner && leave();
        const user = data.session.user.id;
        if (!(await adopt(user))) return;
        const sent = await flush();
        if (sent && wantPull && Date.now() - readMeta().pulledAt > FRESH_MS) await pull(user);
      } catch (error) {
        console.warn('FilmTube: could not sync with your account', error);
      }
    });
  }

  function soon() {
    clearTimeout(timer);
    timer = setTimeout(() => cycle(false), 400);
  }

  /** Call once per page (Base.astro). Never makes the page wait. */
  function start() {
    if (!db || started || !hasWindow) return;
    started = true;
    onQueued(soon);
    cycle(true);
    addEventListener('online', () => cycle(true));
    document.addEventListener('visibilitychange', () => document.visibilityState === 'visible' && cycle(true));
    // another tab changed the copy: let this page redraw too
    addEventListener('storage', (e) => e.key === 'filmtube' && document.dispatchEvent(new Event('filmtube:changed')));
    db.auth.onAuthStateChange((event) => {
      // run outside the sign-in library's own callback, as Supabase advises
      if (event === 'SIGNED_OUT') setTimeout(leave);
      if (event === 'SIGNED_IN') setTimeout(() => cycle(true));
    });
  }

  /** Call just before signing out: sends what is waiting (up to 4 seconds), then clears this browser's copy. */
  async function clear() {
    if (db && hasWindow) {
      const wait = new Promise((resolve) => setTimeout(resolve, 4000));
      await Promise.race([locked(() => flush()).catch(() => {}), wait]);
    }
    leave();
  }

  return { start, clear, flush, pull, cycle };
}
