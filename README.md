# Homefeed

A self-hosted, single-user YouTube client with a finite daily home feed ranked by a model trained on tier-list ratings. See [PLAN.md](PLAN.md) for the full design and milestones.

## Development

The JS package manager is nub; Python packages are managed with [uv](https://docs.astral.sh/uv/). Turborepo orchestrates both.

Copy `.env.example` to `.env` and adjust.

```sh
nub install
uv sync --all-packages
nub run dev    # start all apps
nub run test   # run tests across packages
nub run lint   # lint across packages
```

## Database

API and worker share one SQLite file (`DATABASE_PATH`), opened through `homefeed_core.db.get_session_factory()`, which applies pending migrations on startup. To change the schema, add the next numbered file to `packages/core/src/homefeed_core/db/migrations/` (e.g. `0002_ratings.sql`); never edit an applied one.

## Deployment (Docker Compose)

```sh
cp .env.example .env   # set APP_PASSWORD, SESSION_SECRET, TZ, OPENROUTER_API_KEY, ...
docker compose up -d --build
```

Open `http://<host>:3000` (set `WEB_PORT` in `.env` to change the port). Only `web` publishes a port; `api` is reachable only from the other containers on the compose network (`API_URL` is set to `http://api:8000` for you). `api` and `worker` share the `homefeed_data` volume at `/data`, which holds the SQLite database, trained models and the embedding model cache; `DATA_DIR`/`DATABASE_PATH` from `.env` are overridden to point there.

All three images come from the root `Dockerfile` (targets `api`, `worker`, `web`):

- `api`/`worker`: `uv sync --package homefeed-api|homefeed-worker --frozen --no-dev` into a self-contained venv.
- `web`: `turbo prune @homefeed/web --docker`, then `nub ci` and `turbo run build`. turbo writes the pruned `nub.lock` as `pnpm-lock.yaml` (same format), so the Dockerfile renames it back. The API client is generated from an OpenAPI schema exported in the `openapi` stage, so the web build needs no Python. The image serves the build with [srvx](https://srvx.h3.dev).

## Layout

- `apps/api`: FastAPI app (`homefeed_api`), http://localhost:8000 in dev
- `apps/worker`: APScheduler worker (`homefeed_worker`)
- `apps/web`: TanStack Start frontend (`@homefeed/web`), served on http://localhost:3000 in dev
- `packages/api-client`: TypeScript client generated from the API's OpenAPI schema (`@homefeed/api-client`)
- `packages/core`: Python domain logic (`homefeed_core`)
- `packages/typescript-config`: shared `tsconfig.json` bases
- `packages/eslint-config`: shared ESLint configurations
