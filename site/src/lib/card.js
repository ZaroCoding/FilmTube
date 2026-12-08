// One video card, used both when the site is built and in the browser.
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
export const thumb = (id) => `https://i.ytimg.com/vi/${id}/mqdefault.jpg`;

// the spoken name also says which video, since every card has the same three buttons
const act = (name, id, label, title, video) => `<button type="button" data-act="${name}" data-id="${id}" aria-pressed="false" title="${title}" aria-label="${title}: ${video}">${label}</button>`;

/** meta=false gives the list-wall card: thumbnail and name only, no length. */
export function card(v, { rank, meta = true } = {}) {
  const href = v.added ? `/added/?v=${v.id}` : `/watch/${v.id}/`;
  return `<div class="card" data-card="${v.id}">
    <a class="thumb" href="${href}" aria-label="Play ${esc(v.title)}"><img src="${thumb(v.id)}" alt="" loading="lazy">${meta && v.min ? `<span class="time">${v.min} min</span>` : ''}</a>
    <div class="acts">${act('seen', v.id, '✓', 'Watched', esc(v.title))}${act('like', v.id, '♥', 'Like', esc(v.title))}${act('later', v.id, '＋ later', 'Watch later', esc(v.title))}</div>
    <a href="${href}"><h3>${esc(v.title)}</h3></a>
    ${meta ? `<div class="meta">${esc(v.channel)} · ${cap(v.track)}</div>` : ''}
    ${rank ? `<div class="rank">${rank}</div>` : ''}</div>`;
}
