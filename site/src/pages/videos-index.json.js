import { ALL, compact } from '../lib/videos.js';

export const GET = () => new Response(JSON.stringify(ALL.map(compact)), { headers: { 'Content-Type': 'application/json' } });
