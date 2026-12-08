// The two calls pages need to keep a member's saved videos in their account (logic in sync.js).
import { db } from './supabase.js';
import { makeSync } from './sync.js';

const sync = makeSync(db);

/** Base.astro, once per page: sends waiting changes and reads the account in the background. Returns nothing; never blocks. */
export const startSync = () => sync.start();

/** Profile page, before db.auth.signOut(): sends waiting changes (max 4 s), then clears this browser's copy. */
export const clearLocalCopy = () => sync.clear();
