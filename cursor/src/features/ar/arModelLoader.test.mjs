import test from 'node:test';
import assert from 'node:assert/strict';
import { validateZipBudget } from './arModelLoader.js';

const entry = (uncompressedSize) => ({ _data: { uncompressedSize } });

test('Sketchfab ZIP preflight rejects excessive expanded size', () => {
  assert.throws(
    () => validateZipBudget([entry(70), entry(50)], 100, 10),
    /expanded model package exceeds/i,
  );
  assert.equal(validateZipBudget([entry(40), entry(50)], 100, 10), 90);
});

test('Sketchfab ZIP preflight caps archive file count', () => {
  assert.throws(
    () => validateZipBudget([entry(1), entry(1), entry(1)], 100, 2),
    /too many files/i,
  );
});
