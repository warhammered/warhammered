// @ts-check
import { defineConfig } from 'astro/config';
import sitemap from '@astrojs/sitemap';
import tailwindcss from '@tailwindcss/vite';

// https://astro.build/config
export default defineConfig({
  site: 'https://vishan.wyvemedia.com',
  integrations: [sitemap()],
  vite: {
    resolve: {
      preserveSymlinks: true
    },
    plugins: [tailwindcss()]
  }
});
