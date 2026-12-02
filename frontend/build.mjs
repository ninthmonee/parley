// Bundles src/main.jsx into ../static/app.js and ../static/app.css (fonts go to ../static/fonts/).
// Usage: npm install && npm run build
//        npm run watch                rebuild on every save (same output as build; python3 server.py --dev runs this)
//        npm run watch -- --debug     unminified, with a source map and React's development warnings
import * as esbuild from 'esbuild';
import { existsSync } from 'node:fs';

const watch = process.argv.includes('--watch');
const debug = process.argv.includes('--debug');

// Without a local node_modules, PARLEY_NODE_PATH can point at a shared one.
const shared = process.env.PARLEY_NODE_PATH;
const options = {
  entryPoints: ['src/main.jsx'],
  outfile: '../static/app.js',
  bundle: true,
  minify: !debug,
  sourcemap: debug,
  format: 'iife',
  target: ['chrome110', 'safari16', 'firefox115'],
  jsx: 'automatic',
  // Fonts are separate files with a content hash in the name, so the browser can cache them for good
  // while app.css stays small. The server serves /fonts/<name>-<hash>.woff.
  loader: { '.js': 'jsx', '.woff': 'file' },
  assetNames: 'fonts/[name]-[hash]',
  define: { 'process.env.NODE_ENV': debug ? '"development"' : '"production"' },
  nodePaths: !existsSync('node_modules') && shared ? [shared] : [],
  logLevel: 'info',
};

if (watch) {
  const ctx = await esbuild.context(options);
  await ctx.watch();
} else {
  await esbuild.build(options);
}
