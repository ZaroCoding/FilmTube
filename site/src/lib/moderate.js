// The moderator page. The database refuses all of this to anyone who is not a moderator.
const make = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(Boolean));
  return node;
};
const videoLink = (id, video) => make('a', { className: 'link', href: video?.added_by ? `/added/?v=${id}` : `/watch/${id}/`, textContent: video?.title ?? id });
const who = (p) => (p ? `${p.nickname} · ${p.passing_year}` : 'A member');

export async function mountModeration(db, root) {
  const status = root.querySelector('#status');
  if (!db) return void (status.textContent = 'Not available yet.');
  const { data: { session } } = await db.auth.getSession();
  if (!session) return;
  if (!(await db.rpc('is_moderator')).data) return void (status.textContent = 'This page is for moderators.');
  status.textContent = '';
  root.querySelector('#tools').hidden = false;

  const button = (label, run, ask) => make('button', {
    type: 'button', className: 'textbtn', textContent: label,
    onclick: async () => {
      if (ask && !confirm(ask)) return;
      const { error } = await run();
      status.textContent = error ? 'That did not work. Please try again.' : '';
      await load();
    },
  });
  const fill = (id, items, empty) => root.querySelector(id).replaceChildren(...(items.length ? items : [make('p', { className: 'meta', textContent: empty })]));
  const columns = 'id,video_id,kind,body,hidden,profiles(nickname,passing_year),videos(title,added_by)';

  async function load() {
    const [reports, hiddenPosts, videos, requests, members, blocked, settings] = await Promise.all([
      db.from('reports').select(`post_id,posts(${columns})`).eq('dismissed', false),
      db.from('posts').select(columns).eq('hidden', true),
      db.from('videos').select('id,title,added_by').eq('hidden', true),
      db.from('removal_requests').select('video_id,videos(title,added_by,hidden)'),
      db.from('profiles').select('id,nickname,passing_year').order('nickname'),
      db.from('blocked').select('user_id'),
      db.from('settings').select('votes_to_hide').single(),
    ]);
    if ([reports, hiddenPosts, videos, requests, members, blocked].some((r) => r.error)) {
      return void (status.textContent = 'Could not load. Please reload the page.');
    }

    const posts = new Map(hiddenPosts.data.map((p) => [p.id, { ...p, reports: 0 }]));
    for (const r of reports.data) {
      const post = posts.get(r.post_id) ?? { ...r.posts, reports: 0 };
      post.reports++;
      posts.set(r.post_id, post);
    }
    fill('#posts', [...posts.values()].map((p) => make('div', { className: 'post' },
      make('p', { className: 'meta' }, make('b', { className: 'text-bright', textContent: who(p.profiles) }), ` · ${p.kind} on `, videoLink(p.video_id, p.videos),
        ` · ${p.reports} ${p.reports === 1 ? 'report' : 'reports'}${p.hidden ? ' · hidden' : ''}`),
      make('p', { className: 'serif said', textContent: p.body }),
      button(p.hidden ? 'Show again' : 'Keep', () => db.rpc('set_post_hidden', { post: p.id, hide: false })),
      !p.hidden && button('Hide', () => db.rpc('set_post_hidden', { post: p.id, hide: true })),
      button('Delete', () => db.from('posts').delete().eq('id', p.id), 'Delete this for good?'))), 'Nothing reported.');

    fill('#hidden', videos.data.map((v) => make('p', {}, videoLink(v.id, v), button('Restore', () => db.rpc('restore_video', { video: v.id })))), 'No videos are hidden.');

    const asked = new Map();
    for (const r of requests.data) {
      if (r.videos?.hidden) continue;
      asked.set(r.video_id, { video: r.videos, n: (asked.get(r.video_id)?.n ?? 0) + 1 });
    }
    // "Keep" clears the requests for a video that is still showing
    fill('#asked', [...asked].map(([id, a]) => make('p', {}, videoLink(id, a.video), ` · ${a.n} of ${settings.data?.votes_to_hide ?? 5}`,
      button('Keep', () => db.rpc('restore_video', { video: id }), 'Clear these removal requests?'))), 'No requests.');

    const out = new Set(blocked.data.map((b) => b.user_id));
    fill('#members', members.data.map((m) => {
      const line = make('p', {}, make('span', { textContent: `${who(m)}${out.has(m.id) ? ' · blocked' : ''}` }));
      const name = make('button', { type: 'button', className: 'textbtn', textContent: 'Full name', ariaLabel: `Full name of ${who(m)}` });
      name.onclick = async () => {
        const { data } = await db.rpc('profile_with_name', { who: m.id });
        name.replaceWith(make('span', { className: 'textbtn', textContent: data?.[0]?.full_name ?? 'Not available' }));
      };
      line.append(name);
      if (m.id !== session.user.id) {
        line.append(out.has(m.id)
          ? button('Unblock', () => db.from('blocked').delete().eq('user_id', m.id))
          : button('Block', () => db.from('blocked').insert({ user_id: m.id }), `Block ${m.nickname}? They lose access until unblocked.`));
      }
      return line;
    }), 'No members yet.');
  }

  await load();
}
