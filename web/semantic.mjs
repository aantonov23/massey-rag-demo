// Run the same BGE encoder as the offline Python indexer, off the UI thread.
import * as ort from './ort.wasm.min.mjs';
import {Tokenizer} from './tokenizers.min.mjs';

ort.env.wasm.numThreads = 1;
ort.env.wasm.wasmPaths = new URL('./', import.meta.url).href;

async function read(name, binary = false) {
  const response = await fetch(new URL(name, import.meta.url));
  if (!response.ok) throw Error('Asset unavailable');
  return binary ? response.arrayBuffer() : response.json();
}

async function initialise({parts, bytes, digest}) {
  const tokenizer = new Tokenizer(await read('tokenizer.json'), await read('tokenizer_config.json'));
  const model = new Uint8Array(bytes);
  let loaded = 0;
  await Promise.all(parts.map(async ({name, offset}) => {
    const buffer = await read(name, true);
    model.set(new Uint8Array(buffer), offset);
    loaded += buffer.byteLength;
    self.postMessage({progress: Math.floor(loaded / bytes * 100)});
  }));
  const hash = await crypto.subtle.digest('SHA-256', model);
  const hex = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
  if (hex !== digest) throw Error('Wrong model revision');
  const encoder = await ort.InferenceSession.create(model, {executionProviders: ['wasm']});
  return {encoder, tokenizer};
}

let ready;
self.onmessage = async ({data}) => {
  try {
    ready ??= initialise(data.model);
    const {encoder, tokenizer} = await ready;
    const ids = tokenizer.encode(data.question).ids;
    // BERT truncates tokens between the opening and closing special tokens.
    if (ids.length > 512) ids.splice(511, ids.length - 512);
    const tensor = values => new ort.Tensor('int64', BigInt64Array.from(values, BigInt), [1, ids.length]);
    const result = await encoder.run({
      input_ids: tensor(ids),
      attention_mask: tensor(ids.map(() => 1)),
      token_type_ids: tensor(ids.map(() => 0))
    });
    const output = result.last_hidden_state;
    const cls = output.data.slice(0, 384);
    const norm = Math.hypot(...cls);
    if (!Number.isFinite(norm) || norm === 0) throw Error('Invalid embedding');
    output.dispose();
    self.postMessage({embedding: cls.map(v => v / norm), request: data.request});
  } catch {
    ready = null;
    self.postMessage({failed: true, request: data.request});
  }
};
