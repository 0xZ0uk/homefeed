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

## Layout

- `apps/api`: FastAPI app (`homefeed_api`), http://localhost:8000 in dev
- `apps/worker`: APScheduler worker (`homefeed_worker`)
- `apps/web`: TanStack Start frontend (`@homefeed/web`), served on http://localhost:3000 in dev
- `packages/api-client`: TypeScript client generated from the API's OpenAPI schema (`@homefeed/api-client`)
- `packages/core`: Python domain logic (`homefeed_core`)
- `packages/typescript-config`: shared `tsconfig.json` bases
- `packages/eslint-config`: shared ESLint configurations

## Extractor status and live smoke test

`/status` (API: `GET /status/extractors`) shows how requests to YouTube have been going, aggregated from `extractor_events`. The live Gateway smoke test runs one request per Gateway operation against real YouTube and records the outcome there too. It uses the network, so it is opt-in and never part of `nub run test` or CI: set `GATEWAY_SMOKE_TEST_TIME` (e.g. `05:30`) for the worker to run it daily, or run it by hand with `uv run python -m homefeed_core.smoke_test`. The pytest equivalents run only with `HOMEFEED_LIVE_TESTS=1`.
