import JSZip from 'jszip';
import * as THREE from 'three';

const MAX_INFLATED_BYTES = 400 * 1024 * 1024;
const MAX_ARCHIVE_ENTRIES = 2048;

const normalize = (value = '') =>
  decodeURIComponent(value.split('?')[0].split('#')[0])
    .replaceAll('\\', '/')
    .replace(/^(\.\/)+/, '')
    .replace(/^\/+/, '');

const directoryOf = (path) => {
  const index = path.lastIndexOf('/');
  return index < 0 ? '' : path.slice(0, index + 1);
};

const join = (base, relative) => {
  const parts = `${base}${relative}`.split('/');
  const clean = [];
  for (const part of parts) {
    if (!part || part === '.') continue;
    if (part === '..') clean.pop();
    else clean.push(part);
  }
  return clean.join('/');
};

const base64Bytes = (value) => {
  const binary = atob(value);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes;
};

export function validateZipBudget(
  zipEntries,
  maxBytes = MAX_INFLATED_BYTES,
  maxEntries = MAX_ARCHIVE_ENTRIES,
) {
  if (zipEntries.length > maxEntries) {
    throw new Error(`Model package contains too many files (${zipEntries.length}/${maxEntries}).`);
  }
  let declaredTotal = 0;
  for (const entry of zipEntries) {
    const declared = Number(entry?._data?.uncompressedSize ?? 0);
    if (!Number.isFinite(declared) || declared < 0) {
      throw new Error('Model package contains an invalid expanded size.');
    }
    declaredTotal += declared;
    if (declaredTotal > maxBytes) {
      throw new Error(`Expanded model package exceeds the ${Math.round(maxBytes / 1024 / 1024)} MB safety limit.`);
    }
  }
  return declaredTotal;
}

function makeAsset(entryUrl, objectUrls, meta = {}) {
  const manager = new THREE.LoadingManager();
  return {
    entryUrl,
    manager,
    meta,
    dispose() {
      for (const url of objectUrls) URL.revokeObjectURL(url);
    },
  };
}

async function packageFromEntries(entries, requestedEntry, meta = {}) {
  let entry = normalize(requestedEntry);
  if (!entries.has(entry)) {
    entry = [...entries.keys()].find((name) => /\.(glb|gltf)$/i.test(name)) || '';
  }
  if (!entry) throw new Error('The package does not contain a .glb or .gltf scene.');

  const urls = new Map();
  const objectUrls = [];
  for (const [name, blob] of entries) {
    const url = URL.createObjectURL(blob);
    objectUrls.push(url);
    urls.set(normalize(name), url);
    const basename = normalize(name).split('/').at(-1);
    if (!urls.has(basename)) urls.set(basename, url);
  }

  try {
    let entryUrl = urls.get(entry);
    if (/\.gltf$/i.test(entry)) {
      const text = await entries.get(entry).text();
      const document = JSON.parse(text);
      const base = directoryOf(entry);
      const rewrite = (item) => {
        if (!item?.uri || /^(data:|https?:|blob:)/i.test(item.uri)) return;
        const key = join(base, item.uri);
        const resolved = urls.get(key) || urls.get(normalize(item.uri)) || urls.get(normalize(item.uri).split('/').at(-1));
        if (resolved) item.uri = resolved;
      };
      (document.buffers || []).forEach(rewrite);
      (document.images || []).forEach(rewrite);
      entryUrl = URL.createObjectURL(new Blob([JSON.stringify(document)], { type: 'model/gltf+json' }));
      objectUrls.push(entryUrl);
    }
    return makeAsset(entryUrl, objectUrls, meta);
  } catch (error) {
    objectUrls.forEach((url) => URL.revokeObjectURL(url));
    throw error;
  }
}

export async function prepareLocalAsset(fileList) {
  const files = [...fileList];
  if (!files.length) throw new Error('Select a GLB or a glTF package first.');
  const entries = new Map();
  for (const file of files) {
    entries.set(normalize(file.webkitRelativePath || file.name), file);
  }
  const entry = [...entries.keys()].find((name) => /\.(glb|gltf)$/i.test(name));
  if (!entry) throw new Error('Select a .glb or .gltf scene (plus its .bin/textures when needed).');
  return packageFromEntries(entries, entry, {
    source: 'local',
    name: files.find((file) => normalize(file.webkitRelativePath || file.name) === entry)?.name || entry,
  });
}

export function prepareRemoteAsset(url) {
  let parsed;
  try { parsed = new URL(url); } catch { throw new Error('Enter a valid HTTPS GLB/glTF URL.'); }
  if (parsed.protocol !== 'https:' && parsed.hostname !== '127.0.0.1' && parsed.hostname !== 'localhost') {
    throw new Error('Remote model URLs must use HTTPS.');
  }
  if (!/\.(glb|gltf)$/i.test(parsed.pathname)) {
    throw new Error('Direct URLs must point to a .glb or .gltf file.');
  }
  return makeAsset(parsed.href, [], {
    source: 'url',
    name: decodeURIComponent(parsed.pathname.split('/').at(-1)),
  });
}

export async function downloadSketchfabAsset(request, source, onProgress = () => {}) {
  const response = await request('ar_import_sketchfab', { source });
  const manifest = response.asset;
  if (!manifest?.asset_id || !manifest.size) throw new Error('Sketchfab returned an empty model.');
  if (manifest.size > 250 * 1024 * 1024) throw new Error('Model is too large for live AR (250 MB limit).');

  const output = new Uint8Array(manifest.size);
  let offset = 0;
  while (offset < output.length) {
    const chunk = await request('ar_asset_chunk', {
      asset_id: manifest.asset_id,
      offset,
      length: 1024 * 1024,
    });
    const bytes = base64Bytes(chunk.data);
    output.set(bytes, offset);
    offset += bytes.length;
    onProgress(Math.min(1, offset / output.length));
    if (!bytes.length || chunk.eof) break;
  }
  if (offset !== output.length) throw new Error('Sketchfab model transfer ended early.');

  const blob = new Blob([output], { type: manifest.mime || 'application/octet-stream' });
  if (manifest.payload_kind === 'glb') {
    const url = URL.createObjectURL(blob);
    return makeAsset(url, [url], manifest);
  }

  const zip = await JSZip.loadAsync(await blob.arrayBuffer());
  const entries = new Map();
  const zipEntries = Object.values(zip.files).filter((entry) => !entry.dir);
  validateZipBudget(zipEntries);
  let inflatedBytes = 0;
  for (const entry of zipEntries) {
    const inflated = await entry.async('blob');
    inflatedBytes += inflated.size;
    if (inflatedBytes > MAX_INFLATED_BYTES) {
      throw new Error('Expanded model package exceeded the 400 MB safety limit.');
    }
    entries.set(normalize(entry.name), inflated);
  }
  return packageFromEntries(entries, manifest.entrypoint, manifest);
}

export function looksLikeSketchfab(value) {
  return /(?:sketchfab(?:\.com|:)|\b[a-f0-9]{32}\b)/i.test(value || '');
}
