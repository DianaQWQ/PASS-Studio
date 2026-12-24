import {readFileSync, writeFileSync} from 'node:fs';

const file = new URL('./dist/index.html', import.meta.url);
const html = readFileSync(file, 'utf8')
  .replace(/<script type="module"[^>]*src="([^"]+)"[^>]*><\/script>/g, (_, src) => {
    const script = readFileSync(new URL(src, file), 'utf8').replaceAll('</script', '<\\/script');
    return `<script type="module">${script}</script>`;
  })
  .replace(/<link rel="stylesheet"[^>]*href="([^"]+)"[^>]*>/g, (_, href) =>
    `<style>${readFileSync(new URL(href, file), 'utf8')}</style>`);
writeFileSync(file, html);
