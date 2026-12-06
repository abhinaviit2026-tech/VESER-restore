import bodyUrl from './assets/void-body.png';
import depthUrl from './assets/void-depth.png';
import nebulaUrl from './assets/void-nebula.webp';

export { bodyUrl, nebulaUrl };

const IMAGE_WIDTH = 792;
const IMAGE_HEIGHT = 840;
let artwork;

async function readPixels(url) {
  const image = new Image();
  image.src = url;
  await image.decode();
  const canvas = document.createElement('canvas');
  canvas.width = IMAGE_WIDTH;
  canvas.height = IMAGE_HEIGHT;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(image, 0, 0, IMAGE_WIDTH, IMAGE_HEIGHT);
  return ctx.getImageData(0, 0, IMAGE_WIDTH, IMAGE_HEIGHT).data;
}

function distribution(pixels, isBody) {
  const weights = new Float32Array(pixels.length / 4);
  let total = 0;
  for (let pixel = 0; pixel < weights.length; pixel++) {
    const i = pixel * 4;
    const alpha = pixels[i + 3] / 255;
    const light = Math.max(pixels[i], pixels[i + 1], pixels[i + 2]) / 255;
    total += alpha * (isBody ? 0.09 + light ** 0.85 * 1.7 : light ** 1.2);
    weights[pixel] = total;
  }
  return { pixels, weights, total };
}

export function loadArtwork() {
  artwork ??= Promise.all([readPixels(bodyUrl), readPixels(depthUrl), readPixels(nebulaUrl)])
    .then(([body, depth, nebula]) => ({
      body: distribution(body, true),
      depth,
      nebula: distribution(nebula, false),
    }))
    .catch((error) => {
      artwork = undefined;
      throw error;
    });
  return artwork;
}

function pickPixel({ weights, total }, fraction) {
  const weight = fraction * total;
  let low = 0;
  let high = weights.length - 1;
  while (low < high) {
    const middle = (low + high) >>> 1;
    if (weights[middle] <= weight) low = middle + 1;
    else high = middle;
  }
  return low;
}

export function makeParticles({ body, depth, nebula }, count) {
  let seed = 178329;
  const random = () => {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
    return seed / 4294967296;
  };

  const nebulaCount = Math.min(70000, Math.round(count * 0.2));
  const starCount = 4200;
  const orbitCount = 6200;
  const coreCount = 1600;
  const speechCount = 3600;
  const particles = new Float32Array((count + nebulaCount + starCount + orbitCount + coreCount + speechCount) * 8);
  let offset = 0;

  function put(x, y, z, red, green, blue, kind) {
    particles[offset++] = x;
    particles[offset++] = y;
    particles[offset++] = z;
    particles[offset++] = red;
    particles[offset++] = green;
    particles[offset++] = blue;
    particles[offset++] = random();
    particles[offset++] = kind;
  }

  function sample(image, size, kind) {
    const isBody = kind === 0;
    for (let i = 0; i < size; i++) {
      const pixel = pickPixel(image, random());
      const index = pixel * 4;
      const x = (pixel % IMAGE_WIDTH + random()) / IMAGE_WIDTH * 1056;
      const y = (Math.floor(pixel / IMAGE_WIDTH) + random()) / IMAGE_HEIGHT * 1120;
      const gain = isBody ? 0.79 + 0.13 * random() : 0.59 + 0.23 * random();
      const z = isBody ? (depth[index] / 255 - 0.36) * 0.39 + (random() - 0.5) * 0.023 : -0.24 - random() * 0.15;
      const base = isBody ? 0.009 : 0;
      const red = (image.pixels[index] / 255) ** 1.18 * gain + base;
      const green = (image.pixels[index + 1] / 255) ** 1.18 * gain + base;
      const blue = (image.pixels[index + 2] / 255) ** 1.13 * gain + base * 2;
      put((x - 528) / 520, (600 - y) / 520, z, red, green, blue, kind);
    }
  }

  sample(nebula, nebulaCount, 1);
  for (let i = 0; i < starCount; i++) {
    const x = (random() - 0.5) * 4.9;
    const y = (random() - 0.5) * 2.4;
    const light = random() ** 4 * 0.65;
    put(x, y, -0.5, light * 0.68, light * 0.38, light, 2);
  }
  sample(body, count, 0);
  for (let i = 0; i < orbitCount; i++) {
    const angle = random() * Math.PI * 2;
    const radius = 0.49 + (random() - 0.5) * 0.11;
    const light = 0.32 + random() ** 3 * 0.65;
    put(angle, radius, 0, light * 0.74, light * 0.35, light, 3);
  }
  for (let i = 0; i < coreCount; i++) {
    const angle = random() * Math.PI * 2;
    const radius = random() ** 2.2 * 0.063;
    const light = 0.20 + random() ** 2 * 0.65;
    put(angle, radius, 0, light * 0.8, light * 0.5, light, 4);
  }
  for (let i = 0; i < speechCount; i++) {
    const height = random();
    let lane = (random() - 0.5) * 2;
    const variation = random();
    if (i % 5 === 0) lane = Math.sign(lane) * (1 + random());
    put(height, lane, variation, 1, 1, 1, 5);
  }
  return particles;
}
