// Bundles src/main.jsx into ../static/app.js and ../static/app.css.
// Usage: npm install && npm run build   (or: npm run watch)
import * as esbuild from 'esbuild';
import { existsSync } from 'node:fs';

const fallback = '/opt/npm-tools/node_modules'; // shared modules in the environment this was first built in
const options = {
  entryPoints: ['src/main.jsx'],
  outfile: '../static/app.js',
  bundle: true,
  minify: !process.argv.includes('--watch'),
  sourcemap: process.argv.includes('--watch'),
  format: 'iife',
  target: ['chrome110', 'safari16', 'firefox115'],
  jsx: 'automatic',
  loader: { '.js': 'jsx', '.woff': 'dataurl' }, // fonts are inlined so the server needs no extra routes
  define: { 'process.env.NODE_ENV': process.argv.includes('--watch') ? '"development"' : '"production"' },
  nodePaths: existsSync('node_modules') ? [] : [fallback],
  logLevel: 'info',
};

if (process.argv.includes('--watch')) {
  const ctx = await esbuild.context(options);
  await ctx.watch();
} else {
  await esbuild.build(options);
}
