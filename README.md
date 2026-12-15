# Cloud Inventory API

[![CI](https://github.com/ELAyari/cloud-inventory-api/actions/workflows/ci.yml/badge.svg)](https://github.com/ELAyari/cloud-inventory-api/actions/workflows/ci.yml)

Small Django REST API that inventories cloud resources, filters them by
provider/type/region, exports them as CSV, captures AWS snapshots with
boto3, and answers questions over documents and resources with a small
RAG layer (citations included).

## Architecture

```mermaid
flowchart LR
    client[Client / curl] -->|HTTP| api[Django + DRF]
    api -->|read + write| db[(PostgreSQL)]
    api -->|POST /api/snapshots/| collector[boto3 collector]
    collector -->|describe_instances, list_buckets| aws[(AWS APIs)]
    collector -->|bulk_create resources| db
    api -->|POST /api/documents/, /api/reindex-resources/| rag[RAG ingest + cosine retrieval]
    api -->|POST /api/ask/| rag
    rag -->|chunks + JSON embeddings| db
```

Read endpoints are public. Write endpoints require a DRF token
(`Authorization: Token <key>`).

## Quickstart

```bash
uv sync
uv run python manage.py migrate
uv run python manage.py createsuperuser   # optional, for /admin/
uv run python manage.py runserver
```

With Docker (app + PostgreSQL):

```bash
docker compose up --build
```

## API

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/resources/` | public | List resources. Filters: `?provider=`, `?type=`, `?region=` |
| GET | `/api/resources/{id}/` | public | Retrieve one resource |
| GET | `/api/resources/export/` | public | CSV export of the filtered list |
| GET | `/api/resources/cloudcost/` | public | Latest capture per resource as CloudCost Architect input JSON |
| POST | `/api/snapshots/` | token | Capture AWS inventory for a region |
| POST | `/api/documents/` | token | Ingest a text document as embedded chunks |
| POST | `/api/reindex-resources/` | token | Rebuild resource chunks from the `Resource` table |
| POST | `/api/ask/` | public | Ask a question; answer with ranked citations |
| POST | `/api-token-auth/` | public | Exchange username/password for a token |
| GET | `/api/schema/` | public | OpenAPI schema |
| GET | `/api/docs/` | public | Swagger UI |

### Examples

```bash
# Capture a snapshot of us-east-1 (requires a token)
curl -s -X POST http://localhost:8000/api/snapshots/ \
  -H "Authorization: Token $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"provider": "aws", "region": "us-east-1"}'

# Filter and export
curl -s "http://localhost:8000/api/resources/?region=us-east-1"
curl -s -o resources.csv "http://localhost:8000/api/resources/export/?type=ec2:instance"
```

## RAG Q&A

Documents and cloud resources are indexed as embedded text chunks.
`POST /api/ask/` embeds the question, ranks chunks by cosine similarity,
and answers with citations (`source_type`, `source_id`, `score`, snippet).

```bash
# Ingest a document (requires a token)
curl -s -X POST http://localhost:8000/api/documents/ \
  -H "Authorization: Token $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"title": "Runbook", "text": "Restart postgres, then check the WAL logs."}'

# Index the current resources (requires a token)
curl -s -X POST http://localhost:8000/api/reindex-resources/ \
  -H "Authorization: Token $TOKEN" \
  -H "Content-Type: application/json" -d '{}'

# Ask (public, no token)
curl -s -X POST http://localhost:8000/api/ask/ \
  -H "Content-Type: application/json" \
  -d '{"question": "How do I restart postgres?", "top_k": 5}'
```

Configuration (see `.env.example`): `EMBEDDING_PROVIDER=hash` (default) is a
deterministic offline embedder — no API key needed. Set
`EMBEDDING_PROVIDER=openai` with `EMBEDDING_BASE_URL`/`EMBEDDING_MODEL` for
any OpenAI-compatible embeddings endpoint. Answers are extractive by
default; set `LLM_BASE_URL`/`LLM_MODEL` to generate answers with a chat
model over the retrieved sources (any provider failure falls back to the
extractive answer). If the embedding provider is down during `/ask/`, the
local hash embedder is used for ranking instead of failing the request.

Honest limits: this is a small-corpus learning-grade RAG — vectors live in a
JSON column and cosine runs in Python over every chunk. There is no vector
database, no reranking, and no production scale claim. Its value is the
engineering around it: a pluggable embedder interface, token-auth writes,
deterministic tests with no network or keys, and citations on every answer.

## CloudCost Architect integration

`GET /api/resources/cloudcost/` returns the latest capture of each resource in
the input shape of [CloudCost Architect](https://cloudcost-architect.pages.dev)
(`cost-core`):

```json
{
  "generated_at": "2026-12-09T12:00:00Z",
  "hours_per_month": 730,
  "resources": [
    {"id": "resource-1", "sku": "compute.general.small", "region": "us-east-1",
     "quantity": 1, "hours_per_month": 730, "utilization_bps": 10000}
  ],
  "unmapped": [
    {"id": 2, "provider": "aws", "type": "s3:bucket", "region": "global",
     "identifier": "demo-bucket", "reason": "no default SKU mapping for s3:bucket"}
  ],
  "notes": ["..."]
}
```

Mapping is explicit and conservative: `ec2:instance` maps to
`compute.general.small`; types without a trustworthy default (for example
`s3:bucket`, whose size is not inventoried) are listed under `unmapped` instead
of being given a fake quantity. The CloudCost UI can then import the JSON and
price it with its date-stamped catalog.

CORS origins are configurable through `CORS_ALLOWED_ORIGINS` (comma separated)
and default to the deployed CloudCost UI plus local dev servers.

## Deployment

The API is a standard WSGI app and can run anywhere Python runs. A Render
blueprint is included (`render.yaml`): connect the repo in Render, and it
installs `requirements.txt`, runs migrations, and serves with gunicorn. With no
`DATABASE_URL` set it uses SQLite; point it at PostgreSQL for durable data.
Set `ALLOWED_HOSTS` and `CORS_ALLOWED_ORIGINS` for the public hostnames you use.

Cloudflare Pages can host the CloudCost Architect UI but cannot run Django.

## Tests

```bash
uv run pytest --cov --cov-report=term-missing
uv run ruff check .
```

AWS calls are mocked with [moto](https://github.com/getmoto/moto); no cloud
credentials are needed for tests or CI. CI runs lint plus the pytest suite
against a PostgreSQL service container.

## Design notes

- `Resource` rows are append-only captures: each snapshot inserts one row per
  resource with a shared `captured_at`, so inventory history is preserved.
- S3 buckets are global; they are stored with region `global` rather than the
  region requested in the snapshot.
- Only the `aws` provider is supported today; the `provider` field and the
  snapshot request schema leave room for more.
- RAG chunks are derived data: resource chunks are rebuilt wholesale by
  `POST /api/reindex-resources/`, and document chunks cascade-delete with
  their `Document`.

## License

MIT
