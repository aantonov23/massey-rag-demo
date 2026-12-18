// Only the signed-off public subset is packaged. Refuse a mixed or mismatched index.
export function validate(corpus, vectors) {
  if (corpus.dimension !== 384 || !corpus.chunks.length ||
      vectors.length !== 384 * corpus.chunks.length) throw Error('Invalid index');
  const known = new Map();
  for (const doc of corpus.documents) {
    if (doc.classification !== 'public' || doc.synthetic !== false ||
        doc.approval !== 'approved' || doc.permitted_use !== 'public' ||
        !/^[a-z0-9_-][a-z0-9_.-]*$/i.test(doc.source_id) ||
        !/^[a-f0-9]{64}$/.test(doc.content_hash) || known.has(doc.source_id)) {
      throw Error('Invalid document');
    }
    known.set(doc.source_id, doc);
  }
  const seen = new Set();
  for (const row of corpus.chunks) {
    const doc = known.get(row.source_id);
    if (!doc || doc.content_hash !== row.content_hash || !Number.isInteger(row.page) ||
        row.page <= 0 || typeof row.text !== 'string' || !row.text) throw Error('Invalid passage');
    seen.add(row.source_id);
  }
  if (seen.size !== known.size || !vectors.every(Number.isFinite)) throw Error('Incomplete index');
  return known;
}

export function semantic(corpus, vectors, query) {
  if (query.length !== 384 || !query.every(Number.isFinite)) throw Error('Invalid query vector');
  const scores = [];
  for (let row = 0; row < corpus.chunks.length; row++) {
    let similarity = 0;
    for (let i = 0; i < query.length; i++) similarity += query[i] * vectors[row * 384 + i];
    if (1 - similarity <= corpus.max_distance) scores.push({row, score: similarity});
  }
  return scores.sort((a, b) => b.score - a.score);
}

const tokens = str => str.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];

export function keywordSearch(chunks) {
  const counts = new Map();
  const rows = chunks.map(chunk => {
    const words = tokens(chunk.text);
    const freq = new Map();
    for (const word of words) freq.set(word, (freq.get(word) || 0) + 1);
    for (const word of freq.keys()) counts.set(word, (counts.get(word) || 0) + 1);
    return {freq, length: words.length};
  });
  const average = rows.reduce((n, row) => n + row.length, 0) / rows.length;
  return query => {
    const terms = new Set(tokens(query));
    // BM25 on the eligible passages, with k1 = 1.2 and b = 0.75.
    return rows.map(({freq, length}, row) => {
      let score = 0;
      for (const term of terms) {
        const tf = freq.get(term) || 0;
        if (!tf) continue;
        const idf = Math.log((rows.length + 1) / (counts.get(term) + 0.5));
        score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / average));
      }
      return {row, score};
    }).filter(hit => hit.score > 0).sort((a, b) => b.score - a.score);
  };
}
