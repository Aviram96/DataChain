# Datachain backend

FastAPI service for Datachain. It handles authentication, camera management, recording metadata, playback, download, and server-side integrity verification. Recording itself runs in a separate process.

See the root [`README.md`](../README.md) for full local startup. This file documents backend setup and operator commands.

## Prerequisites

- Python **3.11+** (`python --version`). CI uses Python 3.11.
- **Node.js 22+** is the recommended version for the overall project. The backend itself does not require Node.js.
- **FFmpeg** and **ffprobe** on `PATH` for recording, segment checks, and multi-segment download.
- PostgreSQL, typically from the repository `docker-compose.yml`.

## Virtual environment

### macOS / Linux

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

### Windows (PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

`requirements.txt` is enough to run the API. `requirements-dev.txt` adds Black, Flake8, and Pytest.

Deactivate with `deactivate`.

## Environment variables

Copy [`backend/.env.example`](.env.example) to `backend/.env`.

Required for the API:

- `JWT_SECRET_KEY` — long random string, for example from `openssl rand -hex 32`. The API exits at startup if this is missing or blank.
- `DATABASE_URL` — local default: `postgresql+psycopg://datachain:datachain_dev@localhost:5432/datachain`

Required for recording and verification:

- `PINATA_JWT`
- `DATACHAIN_CONTRACT_ADDRESS`
- `DATACHAIN_PRIVATE_KEY` (or `AMOY_PRIVATE_KEY`)

Optional settings include `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` (default `60`), `CORS_ORIGINS`, `POLYGON_RPC_URL`, `POLYGON_CHAIN_ID`, and `IPFS_GATEWAY`. After changing `.env`, restart Uvicorn.

Never commit real secrets.

## Database migrations

From `backend/` with the virtual environment activated and PostgreSQL running:

```bash
alembic upgrade head
```

Apply migrations through the current head, `20261118_000006`. That revision adds the playback/download `operation` field on verification attempts.

## Run the API

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- Health: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) → `{"status":"ok"}`
- OpenAPI: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

The API does not start FFmpeg or the recording supervisor.

### Authentication

`POST /auth/register` creates an account. Passwords must be 8–64 printable ASCII characters. Duplicate email returns **409**. Passwords are stored with bcrypt.

`POST /auth/login` returns `{"access_token":"...","token_type":"bearer"}`. Wrong email or password returns **401** with the same message.

`GET /auth/me` requires `Authorization: Bearer <token>`.

```bash
curl -s -X POST http://127.0.0.1:8000/auth/register \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"you@example.com\",\"password\":\"your-secure-pass\"}"
```

## Cameras

All camera routes require a JWT. Another user’s camera returns **404**.

| Method | Path | Behavior |
| --- | --- | --- |
| `POST` | `/cameras` | Create a camera. Stream URL must start with `http://`, `https://`, or `rtsp://`. |
| `GET` | `/cameras` | List active cameras. |
| `GET` | `/cameras/archived` | List archived cameras. |
| `GET` | `/cameras/{id}` | Read an active or archived camera. |
| `PATCH` | `/cameras/{id}` | Update an active camera. Archived cameras return **409**. |
| `POST` | `/cameras/{id}/archive` | Archive a camera. Recordings stay. |
| `DELETE` | `/cameras/{id}` | Same archive behavior as `POST .../archive`. |
| `POST` | `/cameras/{id}/restore` | Restore an archived camera under the same id. |
| `POST` | `/cameras/{id}/permanent-delete` | Delete an archived camera that has no recordings and no verification history. Body: `{"confirm_name":"<stored name>"}`. |

Active camera names must be unique per user, case-insensitive. Duplicates return **409**.

List query parameters: `page`, `page_size` (default 10, max 50), `q` (name search), `sort` (`created_at_desc`, `created_at_asc`, `name_asc`, `name_desc`). The active list also accepts `status=online` or `status=offline`.

### Online / offline

List and detail responses include `status`: `"online"` or `"offline"`. A camera is offline if the live stream probe fails, or if ingest stopped after the FFmpeg restart cap (`ingest_offline_at`).

When `status` is `"offline"`, `offline_reason` is:

- `"ingest_failed"` — ingest hit the restart cap
- `"unreachable"` — the stream probe failed
- `null` — the camera is online

If both apply, `ingest_failed` wins. `ingest_offline_at` is the timestamp of that stop, or `null`.

Probe rules:

- **HTTP/HTTPS:** HEAD, then a ranged GET if needed. Any HTTP response, including 4xx/5xx, counts as reachable.
- **RTSP:** `DESCRIBE` of the full configured URL. Only `RTSP/1.0 200` counts as online. An open port is not enough.
- Default ports: HTTP 80, HTTPS 443, RTSP 554.
- Timeout: `CAMERA_PROBE_TIMEOUT_SECONDS` (default `2`).

The badge reports reachability or an earlier ingest stop. It does not mean a segment is being recorded at that moment.

## Recordings, playback, and download

`GET /cameras/{id}/recordings` lists stored segments for an owned camera, including an archived camera. Newest start time first. Optional `started_at` / `ended_at` select overlapping segments.

Each `video_records` row stores camera id, start and end times, `ipfs_cid`, SHA-256 `segment_hash`, and optional `tx_hash`. Camera ingest writes the row after IPFS upload and the chain anchor. A recovered on-chain match may have a null `tx_hash`.

`GET /cameras/{id}/recordings/{record_id}/playback` verifies that segment, then streams the file only when it is verified. Any other result is HTTP **409** JSON and no media.

`GET /cameras/{id}/recordings/download` requires `started_at` and `ended_at`. It verifies every overlapping segment and returns multipart JSON plus one MP4 of the verified portions. No verified segment: HTTP **409** and no file. More than 24 hours: **400**. Concat failure: **502**. Missing FFmpeg: **503**.

Verification compares PostgreSQL metadata, on-chain `getSegment`, the IPFS file, and the file SHA-256. The API fetches IPFS bytes through `IPFS_GATEWAY` (default `https://gateway.pinata.cloud`). The browser does not open that gateway URL.

Playback and download each write one `verification_attempts` row and per-segment minute rows. Statuses include `verified`, `tampered`, `missing`, `unavailable`, and `failed`.

`POST /cameras/{id}/verification-attempts` stores a client-submitted report and does not re-check the chain. `GET /cameras/{id}/verification-attempts` lists attempt headers for an active camera. The dashboard does not display that history.

## Recording

Camera ingest receives a registered stream with FFmpeg and writes segments under `backend/temp/<camera-id>/`. Default segment length is 60 seconds. Closed files must be complete MP4s with a video stream; a SHA-256 fingerprint is stored with the segment.

Passing files stay in `temp/` until Pinata upload, `anchorSegment`, and the database write succeed. Failures stay on disk for retry. Archived cameras are skipped.

Unexpected FFmpeg exits restart after `CCTV_FFMPEG_RESTART_DELAY_SECONDS` (default 2), up to `CCTV_FFMPEG_MAX_RESTARTS` (default 10 for camera ingest). After the cap, the camera is marked `ingest_failed`.

From `backend/` with PostgreSQL running, migrations applied, and recording secrets set:

```bash
python scripts/ingest_camera.py --camera-id <camera-uuid>
python scripts/ingest_camera.py --all
python scripts/ingest_camera.py --supervise
```

`--supervise` is a separate process from the API. It polls active cameras about every 5 seconds, starts recording for new or restored cameras, and stops archived cameras. If ingest stops while the camera remains active, the supervisor retries with backoff from 2 seconds to 30 seconds. That retry does not set `ingest_offline_at`. A PostgreSQL advisory lock prevents two processes from recording the same camera.

Optional flags: `--temp-dir`, `--duration`, `--loop`. RTSP ingest uses TCP transport.

### Hardware-free demo stream

```bash
python scripts/live_camera.py --source /path/to/sample.mp4
```

This serves `http://127.0.0.1:8090/live.mjpg`. Register that URL as the camera stream, then start ingest. `--device` uses a local webcam instead of a file. The dashboard plays saved recordings; it does not embed this live MJPEG URL.

`scripts/simulate_cctv_feed.py` loops a local MP4 to stdout as MPEG-TS. It is a feed helper, not the camera recording path.

## Helper scripts

These commands are for local checks. Camera ingest already uploads, anchors, and saves.

```bash
python scripts/upload_segment_ipfs.py path/to/segment.mp4
python scripts/anchor_segment.py --camera-id UUID --started-at 1700000000 --ended-at 1700000060 --cid bafy... --segment-hash <64-char-sha256-hex>
```

Pinata upload uses the `pinFileToIPFS` HTTP API. Chain writes retry RPC timeouts and gas/fee errors (`ANCHOR_MAX_ATTEMPTS`, default 3). `get_segment` in `app/services/chain_anchor.py` is a view call and needs no private key.

`scripts/chunk_cctv_feed.py` and `scripts/process_temp_chunks.py` split a local file into `chunk_*.mp4` files and run a stub processor that logs success and deletes the chunk. That file-chunk path does not upload to IPFS or write `video_records`. Use `ingest_camera.py` for the implemented recording pipeline.

The live Amoy operator script is separate from Pytest:

```bash
python scripts/amoy_e2e.py preflight
python scripts/amoy_e2e.py run
```

`run` needs testnet credentials and is not part of the default test suite.

## Tests

```bash
pytest -q
```

Most tests mock Pinata and chain calls. Some tests skip when FFmpeg, ffprobe, or PostgreSQL is unavailable. The mocked ingest integration test is:

```bash
pytest -q tests/test_ingest_ipfs_chain_db.py
```

Lint:

```bash
black --check .
flake8 .
```

CI runs Black, Flake8, and Pytest.

## Not implemented

Permanent deletion of cameras that still have recordings, including IPFS pin removal and chain cleanup, is not implemented. Permanent delete currently succeeds only for an archived camera with no recordings and no verification history.
