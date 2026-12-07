// Build-time view of the curated list (written by scripts/09_build_site_list.py).
import videos from '../data/videos.json';

export const ALL = [...videos].sort((a, b) => b.score - a.score || (b.views || 0) - (a.views || 0));
export const TRACKS = [...new Set(videos.map((v) => v.track))].sort();
export const slug = (track) => track.replace(/ /g, '-');
export const byTrack = (track) => ALL.filter((v) => v.track === track);

/** The small form the browser needs for grids and search. */
export const compact = (v) => ({
  id: v.id, title: v.title, channel: v.channel, track: v.track, level: v.level,
  min: Math.round(v.duration_min), views: v.views, date: v.published,
});
