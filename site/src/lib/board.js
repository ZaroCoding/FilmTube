// The leaderboard. Points are worked out by the database, never in the browser.
const make = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(Boolean));
  return node;
};

/** Midnight on the 1st of this month in India (UTC+5:30). */
export function monthStart(now = new Date()) {
  const shift = 5.5 * 3_600_000;
  const india = new Date(now.getTime() + shift);
  return new Date(Date.UTC(india.getUTCFullYear(), india.getUTCMonth(), 1) - shift).toISOString();
}

export async function mountBoard(db, box, buttons) {
  if (!db) return void (box.textContent = 'The leaderboard is not available yet.');
  const { data: { session } } = await db.auth.getSession();
  if (!session) return;

  async function show(period) {
    buttons.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.period === period)));
    const { data, error } = await db.rpc('leaderboard', period === 'month' ? { since: monthStart() } : {});
    if (error) return void (box.textContent = 'Could not load. Please reload the page.');
    if (!data.length) return void (box.textContent = period === 'month' ? 'No points yet this month.' : 'No points yet. Watch a video to be first.');
    const row = (cells, tag = 'td') => make('tr', {}, ...cells.map((c) => make(tag, { textContent: String(c) })));
    box.replaceChildren(make('table', { className: 'board' },
      make('thead', {}, row(['#', 'Member', 'Watched', 'Wrote', 'Added', 'Points'], 'th')),
      make('tbody', {}, ...data.map((p, i) => {
        const line = row([i + 1, `${p.nickname} · ${p.passing_year}`, p.watched, p.commented, p.added, p.points]);
        if (p.user_id === session.user.id) line.className = 'me';
        return line;
      }))));
  }

  buttons.forEach((b) => b.addEventListener('click', () => show(b.dataset.period)));
  await show('all');
}
