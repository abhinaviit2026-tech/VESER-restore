import template from '../../../../NEXIA_Final/index.html?raw';
import field from '../../../../NEXIA_Final/mira-field.js?raw';
import renderer from '../../../../NEXIA_Final/main.js?raw';
import effects from '../../../../NEXIA_Final/effects.js?raw';

const artwork = import.meta.glob([
  '../../../../NEXIA_Final/assets/*.png',
  '!../../../../NEXIA_Final/assets/speaking.png',
], {
  eager: true, query: '?url&no-inline', import: 'default',
});
const assets = Object.fromEntries(Object.entries(artwork).map(([path, url]) => [
  path.split('/').pop().replace(/\.png$/, ''), url,
]));

export const nexiaScene = template
  .replace('</head>', '<style>header,footer,details,#status,#introTitle{display:none!important}</style></head>')
  .replace(/(id="beam"[^>]*value=")150"/, (_, prefix) => `${prefix}0"`)
  .replace('id="embedded" type="application/json">{}', () =>
    `id="embedded" type="application/json">${JSON.stringify(assets)}`)
  .replace(/<script src="[^"]+"><\/script>/g, '')
  .replace('</body>', () =>
    `${[field, renderer, effects].map(source => `<script>${source}</script>`).join('')}</body>`);
