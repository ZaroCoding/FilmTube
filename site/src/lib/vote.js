// The Vote page: suggest a link, vote on open suggestions. Member text goes on the page as plain text only.
import { cap, thumb } from './card.js';
import { videoId } from './community.js';
import { votingLine } from './watch.js';

const make = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(Boolean));
  return node;
};
// the database writes its refusals in plain words; anything else gets a general line
const why = (error) => (error?.code === 'P0001' ? `${error.message}.` : 'That did not work. Please try again.');

export async function mountVoting(db, form) {
  const el = (id) => document.getElementById(id);
  if (!db) return void (el('open').textContent = 'Voting is not available yet.');
  const { data: { session } } = await db.auth.getSession();
  if (!session) return;
  const me = session.user.id;
  const [moderator, status, settings] = await Promise.all([
    db.rpc('is_moderator'), db.rpc('voting_status'), db.from('settings').select('votes_to_add').single(),
  ]);
  const canVote = Boolean(status.data?.[0]?.can_vote);
  const needed = settings.data?.votes_to_add ?? 3;
  el('mine').textContent = votingLine(status.data?.[0]);

  async function load() {
    const found = await db.from('suggestions')
      .select('id,video_id,title,channel,topic,why,suggested_by,profiles(nickname,passing_year),suggestion_votes(user_id)')
      .is('added_at', null).order('created_at', { ascending: false });
    if (found.error) return void (el('open').textContent = 'Could not load. Please reload the page.');
    const items = found.data.map((s) => {
      const own = s.suggested_by === me;
      const votes = s.suggestion_votes.length;
      const voted = s.suggestion_votes.some((v) => v.user_id === me);
      const message = make('span', { className: 'textbtn warn', role: 'status' });
      const act = async (request) => {
        const { error } = await request;
        if (error) return void (message.textContent = why(error));
        await load();
      };
      const youtube = `https://www.youtube.com/watch?v=${encodeURIComponent(s.video_id)}`;
      const row = make('div', { className: 'row' }, make('b', { className: 'text-bright', textContent: `${votes} of ${needed} votes` }));
      if (!own) {
        row.append(make('button', {
          type: 'button', className: voted ? 'btn primary' : 'btn', textContent: voted ? '✓ Voted (undo)' : 'Vote yes', disabled: !voted && !canVote,
          onclick: () => act(voted ? db.from('suggestion_votes').delete().eq('suggestion_id', s.id).eq('user_id', me)
            : db.from('suggestion_votes').insert({ suggestion_id: s.id })),
        }));
      }
      if (own || moderator.data) {
        row.append(make('button', {
          type: 'button', className: 'textbtn', textContent: own ? 'Withdraw' : 'Remove',
          onclick: () => confirm('Remove this suggestion?') && act(db.rpc('drop_suggestion', { which: s.id })),
        }));
      }
      row.append(message);
      const who = s.profiles ? `${s.profiles.nickname} · ${s.profiles.passing_year}` : 'A member';
      return make('div', { className: 'suggestion' },
        make('a', { className: 'thumb', href: youtube, target: '_blank', rel: 'noopener', title: 'Watch on YouTube', ariaLabel: `Watch ${s.title} on YouTube` }, make('img', { src: thumb(s.video_id), alt: '', loading: 'lazy' })),
        make('div', {},
          make('a', { href: youtube, target: '_blank', rel: 'noopener' }, make('h3', { textContent: s.title })),
          make('p', { className: 'meta', textContent: `${s.channel} · ${cap(s.topic)} · suggested by ${own ? 'you' : who}` }),
          s.why && make('p', { className: 'serif said', textContent: s.why }),
          row));
    });
    el('open').replaceChildren(...(items.length ? items : [make('p', { className: 'meta', textContent: 'Nothing is waiting. Suggest one above.' })]));
  }

  form.onsubmit = async (e) => {
    e.preventDefault();
    const { link, topic, why: reason } = Object.fromEntries(new FormData(form));
    const id = videoId(link);
    if (!id) return void (el('sent').textContent = 'Paste a link to a single YouTube video.');
    const send = form.querySelector('button');
    send.disabled = true;
    el('sent').textContent = 'Checking with YouTube…';
    const { error } = await db.rpc('recommend', { video: id, video_topic: topic, reason: String(reason).trim() });
    send.disabled = false;
    if (error) return void (el('sent').textContent = why(error));
    form.reset();
    el('sent').textContent = 'Added to the list below. Ask others to vote.';
    await load();
  };

  await load();
}
