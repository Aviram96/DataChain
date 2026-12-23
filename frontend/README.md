# Datachain frontend

Next.js dashboard for Datachain: landing page, registration, login, camera management, recording review, Watch, and Download.

The browser talks only to the authenticated API. It does not read the blockchain and does not open a public IPFS gateway URL.

See the root [`README.md`](../README.md) for full local startup.

## Prerequisites

- **Node.js 22+** and npm. This is the recommended version for the overall project and the version used in CI.
- Next.js 15 in this package also supports Node.js 20+. Use 22+ when working across the frontend and Hardhat contracts.
- The FastAPI backend must be running for login, cameras, playback, and download.

## Install

```bash
cd frontend
npm install
```

## Scripts

| Command                | Purpose                  |
| ---------------------- | ------------------------ |
| `npm run dev`          | Dev server (Turbopack)   |
| `npm run build`        | Production build         |
| `npm run start`        | Run the production build |
| `npm run lint`         | ESLint                   |
| `npm run format`       | Prettier write           |
| `npm run format:check` | Prettier check           |

The dev server defaults to [http://127.0.0.1:3000](http://127.0.0.1:3000).

## Environment variables

Copy [`frontend/.env.example`](.env.example) to `frontend/.env.local` only if you need a custom API URL.

If `NEXT_PUBLIC_API_URL` is unset, the browser calls same-origin `/api/*`. [`next.config.ts`](next.config.ts) rewrites those requests to `http://127.0.0.1:8000`.

Chain and IPFS settings belong in `backend/.env`, not in the frontend.

## Start

Start PostgreSQL, apply backend migrations, and run the API first. Then:

```bash
cd frontend
npm run dev
```

Open [http://127.0.0.1:3000/register](http://127.0.0.1:3000/register). Recording also requires the backend supervisor:

```bash
cd backend
python scripts/ingest_camera.py --supervise
```

## Routes

- `/` — Landing page with sign up and log in. Signed-in users are sent to `/cameras`.
- `/login` — Log in. Wrong password shows an error toast.
- `/register` — Create an account. Duplicate email shows an error toast.
- `/cameras` — Active camera dashboard: name search, online/offline filter, sort, pagination, edit, and archive.
- `/cameras/new` — Add a camera.
- `/cameras/[id]` — Camera details, date and saved start/end times, Watch, and Download.
- `/cameras/[id]/edit` — Edit an active camera.
- `/cameras/archived` — Archived cameras: restore, view recordings, or permanently delete an empty archived camera.
- `/project-status` — Internal development page. It is not linked from the landing page and does not require login.

Signed-in header links: **Cameras**, **Archive**, **Add camera**, and an account menu with the email and **Log out**.

Camera pages require a session. Expired or invalid JWTs clear `datachain_access_token` in `localStorage` and redirect to `/login`.

## Cameras and recordings

The **Online** / **Offline** badge reports stream reachability, or an earlier ingest stop (`offline_reason` `ingest_failed`). It does not mean a recording is in progress.

On the camera page, choose a date and a saved start and end time, then **Watch**. Playback loads each segment from `GET /cameras/{id}/recordings/{record_id}/playback` after the API verifies it. The next segment is verified before it is preloaded. A segment that fails verification is not played. Tampered segments show **Integrity Verification Failed**. Missing or unavailable segments, and gaps with no saved video, use a caution notice.

After Watch opens a range, **Download** asks the API to verify that range and save an MP4 of the verified portions only. If no segment is verified, nothing is saved. Multi-segment download needs FFmpeg on the backend `PATH`.

The camera page has no Verify button and no verification-history list. Archived cameras can still be opened for playback and download.

## Tests

Lint, format, and production build:

```bash
npm run lint
npm run format:check
npm run build
```

Unit tests use Node.js `node:test`. From `frontend/`:

```bash
node --experimental-strip-types --test "lib/*.test.ts" "components/*.test.ts"
```

CI currently runs lint, Prettier check, and the Next.js build. It does not run these unit tests.

## Not implemented

The dashboard does not include a global “My Videos” page, a live camera preview, client-side chain reads, or a manual Verify control. Integrity checks run on the server during Watch and Download.
