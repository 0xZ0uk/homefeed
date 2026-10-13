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

## End-to-end tests

Playwright flows in `apps/e2e` (view the feed, watch and rate, dismiss, edit a channel prior) run the real web app (`vite dev`) and API against a fake Gateway with a throwaway data dir, so they never touch YouTube or your `data/`. The API side is `apps/e2e/fake_api.py`, which seeds two channels and today's feed; tests reset it before each run.

```sh
nub run --filter @homefeed/e2e e2e:install   # once: download Chromium for Playwright
nub run e2e                                  # turbo run e2e
```

They use ports 8799 (API) and 3799 (web); override with `E2E_API_PORT` / `E2E_WEB_PORT`. `e2e` isn't part of `nub run test`.

## Database

API and worker share one SQLite file (`DATABASE_PATH`), opened through `homefeed_core.db.get_session_factory()`, which applies pending migrations on startup. To change the schema, add the next numbered file to `packages/core/src/homefeed_core/db/migrations/` (e.g. `0002_ratings.sql`); never edit an applied one.

## Layout

- `apps/api`: FastAPI app (`homefeed_api`), http://localhost:8000 in dev
- `apps/worker`: APScheduler worker (`homefeed_worker`)
- `apps/web`: TanStack Start frontend (`@homefeed/web`), served on http://localhost:3000 in dev
- `packages/api-client`: TypeScript client generated from the API's OpenAPI schema (`@homefeed/api-client`)
- `packages/core`: Python domain logic (`homefeed_core`)
- `packages/typescript-config`: shared `tsconfig.json` bases
- `packages/eslint-config`: shared ESLint configurations
