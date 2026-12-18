import assert from 'node:assert/strict';
import test from 'node:test';
import {keywordSearch, semantic, validate} from '../web/search.mjs';

function sample() {
  // Generated in memory, never included in the deployed set of files.
  const id = {source_id: 'demo', content_hash: '1'.repeat(64)};
  const corpus = {
    documents: [{...id, classification: 'public', synthetic: false, approval: 'approved', permitted_use: 'public'}],
    chunks: [
      {...id, page: 1, text: 'Te reo Māori language support'},
      {...id, page: 2, text: 'Library opening hours'}
    ],
    dimension: 384, max_distance: 0.35
  };
  const vectors = new Float32Array(768);
  vectors[0] = vectors[385] = 1;
  return {corpus, vectors};
}

test('reject invalid access metadata before ranking', () => {
  for (const override of [{classification:'local'}, {classification:'restricted'}, {classification:'unknown'},
      {permitted_use:'local'}, {approval:'revoked'}, {approval:'pending'}, {synthetic:true}]) {
    const {corpus, vectors} = sample();
    Object.assign(corpus.documents[0], override);
    assert.throws(() => validate(corpus, vectors));
  }
});

test('reject unknown sources, corrupt citations and broken vector arrays', () => {
  const {corpus, vectors} = sample();
  assert.equal(validate(corpus, vectors).size, 1);
  assert.throws(() => validate(corpus, vectors.slice(1)));
  for (const override of [{source_id:'other'}, {page:0}, {content_hash:'2'.repeat(64)}]) {
    const changed = structuredClone(corpus);
    Object.assign(changed.chunks[1], override);
    assert.throws(() => validate(changed, vectors));
  }
  vectors[0] = NaN;
  assert.throws(() => validate(corpus, vectors));
});

test('cosine search returns a supported passage and abstains on weak matches', () => {
  const {corpus, vectors} = sample();
  const query = new Float32Array(384);
  query[1] = 1;
  assert.deepEqual(semantic(corpus, vectors, query), [{row:1,score:1}]);
  query[1] = 0;
  query[2] = 1;
  assert.deepEqual(semantic(corpus, vectors, query), []);
});

test('keyword search handles macrons, punctuation and no matching terms', () => {
  const {corpus} = sample();
  const search = keywordSearch(corpus.chunks);
  assert.equal(search('Maori')[0].row, 0);
  assert.equal(search('HOURS?')[0].row, 1);
  assert.deepEqual(search('nothing similar'), []);
});
