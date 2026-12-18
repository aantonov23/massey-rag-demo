# Public recruitment search

[Open the anonymous HTTPS demo](https://delightful-desert-00c4b2300.6.azurestaticapps.net/)

The 18 December 2026 release uses Azure Static Web Apps **Free** in East Asia,
resource group `rg-massey-rag-free`, app `massey-rag-demo`. It has 57 original
PDFs, 244 pages and 614 passages. The project owner approved the original files,
including their contact details. The independent demo has no affiliation with
Massey University. A job appearing in the archive may have closed.

The subscription reported no Linux App Service F1 quota in the 12 regions
checked. No App Service plan, Container Apps environment, paid database,
paid monitoring or model endpoint was created. Keep the Azure subscription
active to retain the CV link. Microsoft documents [trial expiry](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/subscription-disabled)
and [Static Web Apps quotas](https://learn.microsoft.com/en-us/azure/static-web-apps/quotas).
On the Free plan the site may stop serving if the monthly bandwidth limit is
exceeded. The release does not upgrade the subscription or authorise spending.

## What visitors receive

- **Search keywords** uses BM25. **Ask a question** compares a BGE query vector
  with the public passage vectors. It shows up to five matching pages and
  abstains when none meets the distance threshold. The excerpts are retrieved
  directly. There is no generative model or hosted inference API.
- The initial index and catalogue total about 1.6 MB before compression.
  Example questions have precomputed query vectors and still rank the current
  passages. A custom question can load about 80 MB of model and WebAssembly
  assets on first use. A modern browser with WebAssembly SIMD is recommended.
  Searches stay in the browser. Azure receives ordinary requests for assets
  and any PDFs opened. The app does not log query text.
- Anyone can download the entire release, including original emails, document
  metadata and indexed text. Only public material belongs in this build.
  Search-engine opt-out headers do not restrict access. Browser validation is
  an integrity check. Source approval is enforced before publication.
- The FastAPI, PostgreSQL and pgvector services remain local. No private
  database port or development API is exposed. The web app has no server-side
  `/search` or `/ask` endpoint.

## Prepare the local tools

The current WSL workspace is already prepared. For a fresh setup, use Python
3.12 with uv, Bash and Node.js 22 with npm. The browser and Azure dependencies
live in ignored caches. Only run the install steps on a fresh cache.

```bash
umask 077
export UV_CACHE_DIR="$PWD/.uv-cache"
export AZURE_CONFIG_DIR="$PWD/.cache/azure"
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.cache/playwright"
uv sync --locked
UV_TOOL_DIR="$PWD/.cache/az-tools" UV_TOOL_BIN_DIR="$PWD/.cache/az-bin" \
  uv tool install --python 3.12 azure-cli==2.94.1
mkdir -p .cache/az-web/licences
cp web/package.json web/package-lock.json .cache/az-web/
npm ci --ignore-scripts --no-audit --no-fund --prefix .cache/az-web
.cache/az-web/node_modules/.bin/playwright install chromium --only-shell
uv run --locked python -c 'from huggingface_hub import snapshot_download; snapshot_download("Qdrant/bge-small-en-v1.5-onnx-Q", revision="aa8f8b060edb00e03bfdd08813a2949946c8ba55", cache_dir=".cache/bge", allow_patterns=["config.json","model_optimized.onnx","special_tokens_map.json","tokenizer.json","tokenizer_config.json"])'
curl -fsSL https://raw.githubusercontent.com/FlagOpen/FlagEmbedding/master/LICENSE -o .cache/az-web/licences/bge.licence
curl -fsSL https://raw.githubusercontent.com/microsoft/onnxruntime/v1.31.1/LICENSE -o .cache/az-web/licences/onnxruntime.licence
curl -fsSL https://raw.githubusercontent.com/microsoft/onnxruntime/v1.31.1/ThirdPartyNotices.txt -o .cache/az-web/licences/onnxruntime-notices.licence
```

In this WSL installation Chromium uses the local audio library under
`.cache/browser-libs/`. Linux systems with the required shared libraries
installed can omit the LD_LIBRARY_PATH setting below.

## Rebuild and check

The owner-reviewed public register is `data/azure/manifest.json`. Its
`source_url` values point at the live host under `/pdf/<source_id>.pdf`.
Keep it, `local_data/`, the Azure CLI session and `dist/` out of Git.
Only the manifest's approved filenames are read from `local_data/`.
New files in the incoming directory remain private until explicitly approved
and added to the separate public register with their exact SHA-256 hashes.

```bash
umask 077
export UV_CACHE_DIR="$PWD/.uv-cache" HF_HUB_OFFLINE=1
export AZURE_CONFIG_DIR="$PWD/.cache/azure"
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.cache/playwright"
export LD_LIBRARY_PATH="$PWD/.cache/browser-libs/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
uv run --locked pytest -q
node tests/browser-search.test.mjs
uv run --locked ruff check .
uv run --locked python scripts/azure_static.py
```

Use the new `dist/static-…/site` path printed by the build. Each build creates
a fresh directory. The following example uses the verified rebuild from
18 December. For the PostgreSQL integration suite see [DOCKER.md](DOCKER.md).

```bash
site="dist/static-rjanrrn3/site"
uv run --locked python scripts/deploy_static.py "$site"
node scripts/test_static.mjs "$site"
```

The verifier compares a fresh export with every staged file, rejects missing,
extra, stale or linked files and checks the original PDFs. Review the release
before publication. The file `scripts/azure_release.py` also supports a separate
FastAPI ZIP preview. No ZIP or Docker image was uploaded to the static site.

## Publish an authorised change

Sign in to the correct subscription if the cached session has expired.
Keep the device code and credentials out of chat and source control.
The deploy script checks the app's Free SKU, project tag and host, then
passes the deployment token to Microsoft's CLI in memory.

```bash
.cache/az-bin/az login --use-device-code --output none
uv run --locked python scripts/deploy_static.py "$site" --publish
node scripts/test_static.mjs "$site" https://delightful-desert-00c4b2300.6.azurestaticapps.net
```

For a withdrawal, disable public access if necessary while preparing the
replacement. Remove the withdrawn entry from the active public register,
retain the owner's decision separately, rebuild from a clean directory,
republish and verify that its old PDF URL is no longer served and its
passages are absent from the live archive. Changing a local file alone does
not update Azure. Previously downloaded copies cannot be recalled.
