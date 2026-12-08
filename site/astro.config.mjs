import { defineConfig } from 'astro/config';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  output: 'static',
  // the project's .env is one level up; only PUBLIC_ values reach the browser
  vite: { envDir: '..', plugins: [tailwindcss()] },
  devToolbar: { enabled: false },
});
