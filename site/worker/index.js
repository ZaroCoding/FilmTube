// The site's Cloudflare Worker. Two jobs:
// 1. Pages: hand every request to the built site exactly as before (same 404 page).
// 2. Keep awake: four times a day (see "triggers" in ../wrangler.jsonc) make one small
//    database request, so the free Supabase project never has a quiet week and is not paused.
//    It needs two Secrets on the Worker (Cloudflare > Workers & Pages > filmtube > Settings >
//    Variables and Secrets): SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY.
//    A failed check ends in an error, which shows as "Exception" under the Worker's
//    Settings > Trigger Events > View events, and in its Logs.

const ATTEMPTS = 3;
const WAIT_MS = [0, 15_000, 60_000];

async function checkOnce(env) {
  const response = await fetch(`${env.SUPABASE_URL.replace(/\/+$/, '')}/rest/v1/rpc/keep_awake`, {
    method: 'POST',
    headers: { apikey: env.SUPABASE_PUBLISHABLE_KEY, 'content-type': 'application/json' },
    body: '{}',
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`Supabase answered ${response.status}: ${text.slice(0, 200)}`);
  return text; // the time of this check, as stored in the database
}

export async function keepAwake(env, wait = (ms) => new Promise((r) => setTimeout(r, ms))) {
  if (!env.SUPABASE_URL || !env.SUPABASE_PUBLISHABLE_KEY) {
    throw new Error('Keep-awake check not set up: add the Secrets SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY to this Worker');
  }
  let last;
  for (let i = 0; i < ATTEMPTS; i++) {
    await wait(WAIT_MS[i]);
    try {
      const at = await checkOnce(env);
      console.log(`Keep-awake check OK (attempt ${i + 1}), database noted ${at}`);
      return at;
    } catch (error) {
      last = error;
      console.warn(`Keep-awake attempt ${i + 1} failed: ${error.message}`);
    }
  }
  throw new Error(`Keep-awake check FAILED after ${ATTEMPTS} attempts: ${last.message}`);
}

export default {
  fetch(request, env) {
    return env.ASSETS.fetch(request);
  },
  async scheduled(controller, env, ctx) {
    await keepAwake(env);
  },
};
