# Local PostgreSQL demo

The [public CV demo](AZURE.md) uses Azure Static Web Apps Free with an
offline-built index. The Docker services below remain local. The Container
Apps design in this document is an alternative that has not been deployed.

Keep the existing ignored .env file private. On a fresh checkout only, generate
three independent credentials before initialising the volumes.

```sh
(umask 077; set -C; for name in POSTGRES_PASSWORD READER_PASSWORD PGADMIN_PASSWORD; do echo "$name=$(openssl rand -hex 20)"; done > .env)
```

Run from the repository root with Docker Compose and uv.

```sh
docker compose up -d --build --wait
uv run --locked scripts/smoke.py
```

Open http://127.0.0.1:8001/ for the app and http://127.0.0.1:5050/ for pgAdmin.
Log in as owner@example.org with PGADMIN_PASSWORD from .env. Open Servers →
Massey RAG with READER_PASSWORD. Expand Databases → rag → Schemas → public →
Tables. For a manual connection inside pgAdmin use host db, port 5432, database
rag and user rag_reader. Host clients use 127.0.0.1 port 55432.

The database and pgAdmin settings use separate named volumes. Stop services
with `docker compose stop`. Initialisation scripts only run on new volumes.
Changing .env alone does not rotate existing credentials.

The app uses a read-only role. The migration service runs Alembic with local
administrator credentials. The empty image has no approved sources. Its smoke
test checks abstention. The build fetches unpinned model weights, and the
pgAdmin image follows latest. Never expose these development services publicly.

Integration tests replace the contents of the dedicated rag_test corpus.
Use only the disposable test database. With model weights cached locally run

```sh
. ./.env
export TEST_DATABASE_URL="postgresql+psycopg://postgres:$POSTGRES_PASSWORD@127.0.0.1:55432/rag_test"
HF_HUB_OFFLINE=1 RUN_BGE=1 uv run --locked pytest
```

Without TEST_DATABASE_URL the database tests skip. CI supplies a pgvector service.

## Before a public release

Obtain owner approval for each source, redistribution of the image and model,
and any cloud spending. Prepare a fresh public-only manifest, snapshot and
matching vector database with the same model. Review a separate release build
that packages only those approved assets. Never copy the local data or index
directories wholesale. Verify known citations and abstention locally before
publishing. Keep access logging disabled and withdraw revoked releases.

The proposed Azure Container Apps configuration uses port 8000, HTTPS ingress,
consumption billing and zero to one replica. Verify anonymous HTTPS, health,
search, citation resolution and abstention after an authorised deployment.

## Private development corpus

The separate development service uses the existing PostgreSQL container and
database rag_dev. Open http://127.0.0.1:8002/ on a trusted local machine only.
The UI and PDF links have no user authentication. Never forward this port.
To start the already provisioned service after stopping it, run

```sh
LOCAL_UID=$(id -u) LOCAL_GID=$(id -g) docker compose --env-file .env --env-file .env.dev -f compose.yaml -f compose.dev.yaml up -d --wait dev
```

In pgAdmin register a separate server with host db, port 5432, maintenance
database rag_dev, user dev_reader and DEV_PASSWORD from the ignored .env.dev.
The public reader cannot connect. The PDF copies, local approval manifest and
snapshot are in local_data. Keep these files and the database volume private.
The manifest date records the local import. Source URLs refer to local copies.
scripts/setup_dev.py is a one-time bootstrap for a new database only.
Stop the development service before revoking a source or changing the corpus.
