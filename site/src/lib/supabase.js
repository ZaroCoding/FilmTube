// Connection to the members' database. Both values are public; the database rules do the protecting.
import { createClient } from '@supabase/supabase-js';

const url = import.meta.env.PUBLIC_SUPABASE_URL;
const key = import.meta.env.PUBLIC_SUPABASE_PUBLISHABLE_KEY;

// null when the values are missing, so the rest of the site keeps working
export const db = url && key ? createClient(url, key, { auth: { flowType: 'pkce' } }) : null;
