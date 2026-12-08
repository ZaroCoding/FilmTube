// Notes ("watch this because...") and comments on a video, with reporting.
// Everything typed by members is put on the page as plain text, never as HTML.
// What each person may do is enforced by the database; the buttons here only follow it.
const KINDS = [
  { kind: 'note', title: 'Notes', max: 200, ask: 'Watch this because…', empty: 'No notes yet.' },
  { kind: 'comment', title: 'Comments', max: 1000, ask: 'Say something about this video', empty: 'No comments yet.' },
];

const make = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(Boolean));
  return node;
};
const button = (label, onclick, className = 'textbtn') => make('button', { type: 'button', className, onclick, textContent: label });
const day = (iso) => new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });

export async function mountPosts(db, root, videoId) {
  if (!db) return;
  const { data: { session } } = await db.auth.getSession();
  if (!session) return;
  const me = session.user.id;
  const moderator = Boolean((await db.rpc('is_moderator')).data);

  const sections = KINDS.map((k) => {
    const list = make('div');
    const message = make('p', { className: 'meta', role: 'status' });
    const box = make('textarea', { className: 'field', rows: 2, maxLength: k.max, required: true, placeholder: k.ask });
    box.setAttribute('aria-label', k.ask);
    const form = make('form', { className: 'say' }, box, make('button', { className: 'btn', textContent: `Add ${k.kind}` }));
    form.onsubmit = async (e) => {
      e.preventDefault();
      const body = box.value.trim();
      if (!body) return;
      form.lastChild.disabled = true;
      const { error } = await db.from('posts').insert({ video_id: videoId, kind: k.kind, body });
      form.lastChild.disabled = false;
      if (error) return void (message.textContent = 'Could not post it. Please try again.');
      box.value = '';
      message.textContent = '';
      await load();
    };
    root.append(make('h2', { textContent: k.title }), list, form, message);
    return { ...k, list, message };
  });

  let blocked = new Set(); // only moderators can read this list, and only they still see these posts

  function show(post, section, reported, count) {
    const mine = post.user_id === me;
    const who = post.profiles ? `${post.profiles.nickname} · ${post.profiles.passing_year}` : 'A member';
    const body = make('p', { className: 'serif said', textContent: post.body });
    const acts = make('span');
    const item = make('div', { className: 'post' },
      make('p', { className: 'meta' }, make('b', { className: 'text-bright', textContent: who }), ` · ${day(post.created_at)}`, acts),
      post.hidden && make('p', { className: 'meta warn', textContent: 'Hidden from others until a moderator checks it.' }),
      blocked.has(post.user_id) && make('p', { className: 'meta warn', textContent: 'From a blocked member. Only moderators can see it.' }),
      body);
    const done = async (request, failed = 'That did not work. Please try again.') => {
      const { error } = await request;
      if (error) return void (section.message.textContent = failed);
      section.message.textContent = '';
      await load();
    };

    if (mine) {
      acts.append(button('Edit', () => {
        const box = make('textarea', { className: 'field', rows: 3, maxLength: section.max, value: post.body });
        box.setAttribute('aria-label', 'Edit your text');
        const row = make('div', { className: 'say' }, box,
          button('Save', () => box.value.trim() && done(db.from('posts').update({ body: box.value.trim() }).eq('id', post.id)), 'btn'),
          button('Cancel', () => load(), 'btn'));
        body.replaceWith(row);
        box.focus();
      }));
    }
    if (mine || moderator) {
      acts.append(button('Delete', () => confirm('Delete this for good?') && done(db.from('posts').delete().eq('id', post.id))));
    }
    if (!mine) {
      acts.append(reported ? make('span', { className: 'textbtn', textContent: 'Reported' })
        : button('Report', () => confirm('Report this to the moderators?') && done(db.from('reports').insert({ post_id: post.id }))));
    }
    if (moderator) {
      if (count) acts.append(make('span', { className: 'textbtn warn', textContent: `${count} ${count === 1 ? 'report' : 'reports'}` }));
      // "Keep" also settles the reports made so far
      if (post.hidden || count) acts.append(button(post.hidden ? 'Show again' : 'Keep', () => done(db.rpc('set_post_hidden', { post: post.id, hide: false }))));
      if (!post.hidden) acts.append(button('Hide', () => done(db.rpc('set_post_hidden', { post: post.id, hide: true }))));
    }
    return item;
  }

  async function load() {
    const posts = await db.from('posts').select('id,user_id,kind,body,hidden,created_at,profiles(nickname,passing_year)')
      .eq('video_id', videoId).order('created_at');
    if (posts.error) {
      for (const s of sections) s.message.textContent = 'Could not load. Please reload the page.';
      return;
    }
    // members see their own reports; moderators see everyone's
    const ids = posts.data.map((p) => p.id);
    const reports = ids.length ? (await db.from('reports').select('post_id,user_id,dismissed').in('post_id', ids)).data ?? [] : [];
    if (moderator) blocked = new Set((await db.from('blocked').select('user_id')).data?.map((b) => b.user_id));
    for (const section of sections) {
      const items = posts.data.filter((p) => p.kind === section.kind).map((p) => show(p, section,
        reports.some((r) => r.post_id === p.id && r.user_id === me),
        reports.filter((r) => r.post_id === p.id && !r.dismissed).length));
      section.list.replaceChildren(...(items.length ? items : [make('p', { className: 'meta', textContent: section.empty })]));
    }
  }

  await load();
}
