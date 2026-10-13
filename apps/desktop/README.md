# @homefeed/desktop

The Electron shell: Homefeed as a desktop app. It starts the Python API (with the worker's jobs in the same process, `RUN_WORKER_IN_API=true`) and the web server (`HOMEFEED_MODE=desktop`) as child processes, then shows the web app in a window. Closing the window hides it to the tray so feeds keep refreshing; Quit (tray menu) stops everything.

Main process only, compiled with plain `tsc` (`src/main/` → `dist/main/`, ES modules). There is no renderer code: the window loads the web app over HTTP, the splash is a `data:` URL and the error window is a native message box, so no bundler or preload script is needed.

## Running it (development)

From the repo root, after `nub install` and `uv sync --all-packages`:

```sh
nub run desktop
```

That builds `@homefeed/web` and this package (`turbo run build --filter=@homefeed/desktop...`), then runs `electron .` here. `nub run --filter @homefeed/desktop dev` skips the web build (rebuild it yourself after changing `apps/web`). Electron downloads its binary on the first run.

It uses your real desktop profile (`~/.config/Homefeed` on Linux), not the repo's `data/` or `.env`. To try it against a throwaway profile:

```sh
HOMEFEED_USER_DATA_DIR=/tmp/homefeed-desktop-test nub run desktop
```

If Electron starts as plain Node (`does not provide an export named 'BrowserWindow'`), `ELECTRON_RUN_AS_NODE` is set in your shell; unset it.

The desktop shell isn't part of `nub run dev`. `nub run test|lint|check-types` cover it; unit tests never launch Electron.

## What it does on launch

1. Takes the single-instance lock (a second launch shows the existing window and exits).
2. Picks two free ports on `127.0.0.1` (API, web) and generates `DESKTOP_TOKEN` and `SESSION_SECRET` (32 random bytes each, new every launch).
3. Starts the API and the web server (see below), showing a splash window until the API answers `GET /health` with 200 and the web server answers at all (401 without a session). Startup times out after 120 s.
4. Opens the main window at `http://127.0.0.1:<web>/desktop-auth?token=…&next=/`, which signs in and redirects to the feed.

With `--hidden` (how "Start at login" launches it) there is no splash or window; the app starts in the tray.

On failure (missing files, a child exiting while starting, timeout) both children are stopped and an error box offers Retry, Open logs and Quit. A child that dies later is restarted, at most 3 times per 10 minutes; then the error box.

The window is sandboxed (`contextIsolation`, no `nodeIntegration`, `sandbox`), may only navigate within the web server's origin, and opens other `http(s):`/`mailto:` links in the default browser; new windows are denied (same-origin ones load in the main window). Only the `fullscreen` and `clipboard-sanitized-write` permissions are granted. Its size, position and maximized state are saved in `window-state.json`.

Tray menu: Open Homefeed, Start at login (packaged builds only: Windows uses `app.setLoginItemSettings`, Linux an XDG autostart entry `~/.config/autostart/homefeed.desktop` pointing at the AppImage), Open data folder, Open logs, Quit Homefeed.

## Files

Under Electron's `userData` (`~/.config/Homefeed` on Linux, `%APPDATA%\Homefeed` on Windows), or `HOMEFEED_USER_DATA_DIR`:

- `data/`: `DATA_DIR` (database `homefeed.sqlite` = `DATABASE_PATH`, models, embedding model cache).
- `logs/`: `main.log` (the shell), `api.log`, `web.log` (children's stdout/stderr; the token is masked). Each rotates at 5 MB to `name.1.log`, `name.2.log`.
- `window-state.json`.

## Child processes

Both children inherit the shell's environment plus the variables below. On Linux/macOS they are spawned detached (own process group) and stopped with SIGTERM to the group, then SIGKILL after 5 s; on Windows with `taskkill /pid <pid> /T /F`. If the shell exits any other way, a `process.on("exit")` handler kills both trees. (A shell killed with SIGKILL can't clean up: its children are orphaned.)

**API** (cwd: the data dir, so the settings' `.env` lookup can't find the repo's `.env`):

```
<python> -I -u -X utf8 -m uvicorn homefeed_api.main:app --host 127.0.0.1 --port <api> --no-access-log
```

Env: `DATA_DIR`, `DATABASE_PATH`, `RUN_WORKER_IN_API=true`, `EMBEDDING_PROVIDER=local`, `EMBEDDING_MODEL=BAAI/bge-small-en-v1.5`, `LLM_PROVIDER=openrouter` (tagging is skipped until a key is entered in Settings), `HOMEFEED_JS_RUNTIME=<Electron executable>` and `ELECTRON_RUN_AS_NODE=1` (yt-dlp runs Electron as its Node). `PYTHONHOME`, `PYTHONPATH` and `VIRTUAL_ENV` are dropped; `-I` also ignores other `PYTHON*` variables and user site-packages.

**Web** (cwd: the web root):

```
<Electron executable> <srvx bin> serve --prod --entry=dist/server/server.js --static=../client
```

Env: `ELECTRON_RUN_AS_NODE=1`, `NODE_ENV=production`, `NO_COLOR=1`, `HOST=127.0.0.1`, `PORT=<web>`, `API_URL=http://127.0.0.1:<api>`, `HOMEFEED_MODE=desktop`, `DESKTOP_TOKEN`, `SESSION_SECRET`.

## Runtime layout

`src/main/paths.ts` is the contract; packaging must produce the packaged layout exactly.

### Dev (`electron .` in `apps/desktop`, `app.isPackaged` false)

|          | Path                                                                                                                             |
| -------- | -------------------------------------------------------------------------------------------------------------------------------- |
| Python   | `<repo>/.venv/bin/python` (`.venv\Scripts\python.exe` on Windows), from `uv sync --all-packages`                                 |
| Web root | `<repo>/apps/web` after `vite build` (`dist/server/server.js`, `dist/client/`), dependencies from the workspace's `node_modules` |
| srvx     | this package's `srvx` devDependency (`srvx/bin/srvx.mjs`)                                                                        |

`<repo>` is two directories above `app.getAppPath()`. Dev runs the production web build rather than `vite dev`: it is the same code path as the packaged app, and `vite dev` would load the repo's `.env` into the web process.

### Packaged (`app.isPackaged`)

Under `process.resourcesPath` (`resources/` next to the executable on Windows and inside the AppImage):

```
resources/
  app.asar                      this package: package.json, dist/main/**, assets/icon.png
  python/                       standalone CPython (e.g. python-build-standalone, 3.13) with
                                homefeed-api and its dependencies installed into its own
                                site-packages, non-editable (as `uv sync --package homefeed-api
                                --frozen --no-dev --no-editable` would; uvicorn comes with
                                fastapi[standard])
    python.exe                  Windows interpreter
    bin/python3                 Linux interpreter
  web/                          apps/web after `vite build`, plus its production dependencies
    package.json                apps/web/package.json (its "type": "module" is required)
    dist/server/server.js       + dist/server/assets/**
    dist/client/**              static assets
    node_modules/               production dependencies of @homefeed/web, resolvable from
                                dist/server/ by Node's normal lookup (hoisted/flat, no
                                symlinks out of web/), including srvx at
                                node_modules/srvx/bin/srvx.mjs (pin the version in nub.lock)
```

The shell checks for the interpreter, `web/dist/server/server.js` and `web/node_modules/srvx/bin/srvx.mjs` before starting and reports what's missing. `app.asar` needs only this package's `package.json`, `dist/` and `assets/` (no runtime npm dependencies). On Windows the shell sets the AppUserModelID `app.homefeed.desktop`; use the same `appId` for the installer.

## Icon

`assets/icon.svg` is a placeholder (TODO: a real icon); `assets/icon.png` (256×256) is rendered from it (`rsvg-convert -w 256 -h 256 icon.svg -o icon.png`) and used for the windows and the tray. Generate the Windows `.ico` from the PNG when packaging.
