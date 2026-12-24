import { defineConfig } from 'vite';
import { resolve } from 'node:path';
// The canonical SQLite implementation lives in ../storage. Resolve its
// browser-only SQL.js runtime from this app, even without a root node_modules symlink.
export default defineConfig({
  base: './',
  resolve: { alias: { 'sql.js': resolve(import.meta.dirname, 'node_modules/sql.js/dist/sql-wasm.js'), 'frappe-gantt-style': resolve(import.meta.dirname, 'node_modules/frappe-gantt/dist/frappe-gantt.css') } },
  build: { rollupOptions: { input: { main: resolve(import.meta.dirname,'index.html') } } }
});
