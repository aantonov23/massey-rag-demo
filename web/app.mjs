import {keywordSearch, semantic, validate} from './search.mjs';

const element = id => document.getElementById(id);
const input = element('query');
const results = element('results');
const status = element('status');
const examples = element('examples');
const form = element('search');
const clear = element('clear');
let archive, vectors, keywords, sources, worker;
let request = 0;
let waiting = false;

function reset() {
  request++;
  waiting = false;
  status.textContent = '';
  clear.hidden = true;
  examples.hidden = false;
  results.replaceChildren();
}
clear.addEventListener('click', () => { reset(); input.value = ''; input.focus(); });
input.addEventListener('input', () => { if (archive) reset(); });

function excerpt(text, terms) {
  const paragraph = document.createElement('p');
  if (!terms) {
    paragraph.textContent = text;
    return paragraph;
  }
  const normalise = token => token.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '');
  const words = new Set(normalise(terms).match(/[\p{L}\p{N}]+/gu) || []);
  for (const token of text.split(/([\p{L}\p{N}]+)/gu)) {
    if (words.has(normalise(token))) {
      const mark = document.createElement('mark');
      mark.textContent = token;
      paragraph.append(mark);
    } else {
      paragraph.append(token);
    }
  }
  return paragraph;
}

function display(hits, terms) {
  waiting = false;
  results.replaceChildren();
  const selected = new Set();
  for (const {row} of hits) {
    const chunk = archive.chunks[row];
    const doc = sources.get(chunk.source_id);
    const key = chunk.source_id + '/' + chunk.page;
    if (selected.has(key)) continue;
    selected.add(key);
    const item = document.createElement('article');
    const head = document.createElement('div');
    const link = document.createElement('a');
    link.href = '/pdf/' + encodeURIComponent(doc.source_id) + '.pdf#page=' + chunk.page;
    link.textContent = 'Open PDF at page ' + chunk.page + ' ↗';
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    const meta = document.createElement('small');
    meta.textContent = doc.source_id + ' · Version ' + doc.version;
    head.append(link, meta);
    item.append(head, excerpt(chunk.text, terms));
    results.append(item);
    if (selected.size === 5) break;
  }
  const label = selected.size === 1 ? ' passage' : ' passages';
  if (selected.size) {
    status.textContent = selected.size + label + (terms ? ' matching your keywords' : ' related to your question');
  } else {
    status.textContent = terms ? 'No keywords matched. Try fewer words.' :
      'I couldn’t find enough evidence to answer. Try different wording or search keywords.';
  }
}

function failure() {
  worker?.terminate();
  worker = null;
  if (!waiting) return;
  waiting = false;
  status.textContent = 'Semantic search couldn’t load. You can still search keywords or try again.';
}

function ask(question) {
  const cached = archive.examples.find(item => item.question === question);
  if (cached) {
    display(semantic(archive, vectors, cached.embedding));
    return;
  }
  waiting = true;
  status.textContent = 'Preparing semantic search in this browser…';
  if (!worker) {
    worker = new Worker('/assets/semantic.mjs', {type: 'module'});
    worker.onerror = failure;
    worker.onmessage = ({data}) => {
      if (!waiting) return;
      if (data.progress !== undefined) {
        status.textContent = data.progress < 100 ? 'Loading the search model… ' + data.progress + '%' :
          'Comparing your question with the archive…';
      } else if (data.request === request) {
        if (data.failed) failure();
        else display(semantic(archive, vectors, data.embedding));
      }
    };
  }
  worker.postMessage({request, model: archive.model, question});
}

form.addEventListener('submit', event => {
  event.preventDefault();
  const query = input.value.trim();
  if (!archive || !query) { input.focus(); return; }
  request++;
  waiting = false;
  results.replaceChildren();
  examples.hidden = true;
  clear.hidden = false;
  if (event.submitter?.value === 'ask') {
    try { ask(query); } catch { failure(); }
  } else {
    display(keywords(query), query);
  }
});

async function start() {
  const response = await fetch('/archive.json');
  if (!response.ok) throw Error('Archive unavailable');
  const data = await response.json();
  const matrix = await fetch('/vectors.bin');
  if (!matrix.ok) throw Error('Index unavailable');
  const raw = await matrix.arrayBuffer();
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', raw));
  if (Array.from(hash, b => b.toString(16).padStart(2, '0')).join('') !== data.vector_hash) {
    throw Error('Stale index');
  }
  vectors = new Float32Array(raw);
  sources = validate(data, vectors);
  keywords = keywordSearch(data.chunks);
  archive = data;
  const pages = new Set(data.chunks.map(c => c.source_id + '/' + c.page)).size;
  element('stats').textContent = 'Recruitment archive · ' + sources.size + ' PDFs · ' + pages + ' pages';
  for (const {question} of data.examples) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = question;
    button.addEventListener('click', () => {
      input.value = question;
      form.requestSubmit(form.querySelector('[value=ask]'));
    });
    element('prompts').append(button);
  }
  for (const button of form.querySelectorAll('button')) button.disabled = false;
  reset();
}
start().catch(() => { status.textContent = 'The archive could not be loaded. Please refresh this page.'; });
