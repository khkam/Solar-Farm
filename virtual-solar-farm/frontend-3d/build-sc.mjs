import { build } from 'esbuild';
import fs from 'node:fs';
const [entry, out, title, aria, floorLabel] = process.argv.slice(2);
await build({ entryPoints: [entry], bundle: true, minify: true, format: 'iife', outfile: `dist/${out}.js`, target: 'es2020' });
const js = fs.readFileSync(`dist/${out}.js`, 'utf8').replace(/<\/script/gi, '<\\/script');
const xb = fs.readFileSync('Xbot.glb').toString('base64');
const html = fs.readFileSync('sc-template.html', 'utf8')
  .replace('/*TITLE*/', title).replace('/*ARIA*/', aria).replace('/*FLOORLABEL*/', floorLabel)
  .replace('<script>/*APP*/</script>', () => `<script>window.__XBOT_B64="${xb}";</script><script>${js}</script>`);
fs.mkdirSync(`out/${out}`, { recursive: true });
fs.writeFileSync(`out/${out}/index.html`, html);
console.log('ok', out, (html.length / 1024).toFixed(0) + ' KB');
