import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import { resolve } from 'node:path';

// La sortie va directement dans static/, que server.py sert déjà tel quel
// (StaticFiles(STATIC_DIR, html=True)) : aucun changement côté serveur.
export default defineConfig({
    plugins: [svelte()],
    build: {
        // Le serveur sert ce dossier tel quel : la construction écrit donc
        // directement là où Python le cherche, à côté de server.py.
        outDir: resolve(__dirname, '../backend/static'),
        emptyOutDir: true,
        target: 'es2022',
        // Un seul fichier JS et un seul CSS : sur un lien Wi-Fi domestique, le coût
        // d'un aller-retour supplémentaire dépasse le gain d'un découpage.
        rollupOptions: {
            output: {
                entryFileNames: 'assets/app-[hash].js',
                chunkFileNames: 'assets/app-[hash].js',
                assetFileNames: 'assets/[name]-[hash][extname]',
            },
        },
    },
});
