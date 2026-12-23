# DataChain

DataChain is a decentralized, tamper-evident CCTV video management system. It stores one-minute video segments on IPFS, anchors each segment’s content identifier and SHA-256 hash on Polygon, and keeps queryable metadata in PostgreSQL. During playback and download, the backend checks the stored record, the on-chain anchor, and the retrieved file before any video bytes are returned. Integrity verification detects tampering by comparing footage with the data registered on the blockchain. It does not prevent a stored file from being altered.

This repository is the final implementation of the project: authentication, camera management, recording, decentralized storage, on-chain anchoring, and automatic integrity verification.

Contributor conventions are in [`AGENTS.md`](AGENTS.md). Delivery history is in [`ROADMAP.md`](ROADMAP.md).

## Overview

Centralized CCTV storage can be edited, deleted, or overwritten without a reliable record of the original footage. DataChain keeps large video files off-chain and stores only cryptographic identifiers and metadata on-chain. A later change to a stored segment changes its hash. Verification detects that mismatch against the data registered on the blockchain.

Users register, add cameras, and review saved recordings from a web dashboard. Recording is performed by a separate backend process. The browser never reads the blockchain and never opens a public IPFS gateway URL.

## Features

- Account registration and login with hashed passwords and JWT sessions
- Camera creation, editing, archiving, restoration, and permanent deletion of empty archived cameras
- Camera dashboard with name search, an online/offline filter, sorting, and pagination
- Stream reachability status for HTTP, HTTPS, and RTSP cameras
- Continuous recording of registered camera streams into one-minute MP4 segments
- Hardware-free demo ingest from a local video file
- IPFS upload through Pinata, Polygon anchoring, and PostgreSQL provenance
- Camera-page recording review by date and saved start and end times
- Continuous Watch playback of a selected range
- Download of a selected range as one MP4
- Automatic server-side tamper detection against registered blockchain data before playback and download
- On-screen notices when a segment is tampered, missing, unavailable, or unverifiable

## Architecture

DataChain uses a hybrid Web2/Web3 design:

1. **Frontend** (`frontend/`): Next.js dashboard for accounts, cameras, Watch, and Download.
2. **Backend API** (`backend/`): FastAPI service for authentication, camera management, recording metadata, playback, download, and verification.
3. **Recording process** (`backend/scripts/ingest_camera.py`): FFmpeg ingest, integrity check, IPFS upload, chain anchor, and database write. The API does not start this process.
4. **PostgreSQL**: users, cameras, video records, and verification audit rows.
5. **IPFS (Pinata)**: one-minute MP4 segment files, addressed by CID.
6. **Polygon smart contract** (`contracts/contracts/Datachain.sol`): owner-only `anchorSegment` writes and public `getSegment` reads.

Large files stay on IPFS. The chain stores the camera identifier, time window, CID, and segment hash. PostgreSQL stores the same provenance for listing and access control.

## Technology stack

| Area | Technology |
| --- | --- |
| Frontend | Next.js 15, React 19, TypeScript, Tailwind CSS |
| Backend | Python, FastAPI, SQLAlchemy, Alembic, bcrypt, JWT, Web3.py |
| Video | FFmpeg and ffprobe |
| Database | PostgreSQL 16 |
| Storage | IPFS via the Pinata `pinFileToIPFS` HTTP API |
| Chain | Solidity, Hardhat 3, Polygon Amoy testnet |
| Local database | Docker Compose |

## Recording and storage workflow

1. A signed-in user registers a camera with an `http://`, `https://`, or `rtsp://` stream URL.
2. The operator starts the recording supervisor. The API does not start recording by itself.
3. FFmpeg receives the stream and writes one-minute MP4 segments under `backend/temp/<camera-id>/`.
4. Each closed segment is checked for a complete MP4 container, a video stream, and a SHA-256 fingerprint.
5. A passing segment is uploaded to Pinata. The returned CID is anchored on-chain with `anchorSegment`.
6. After a successful anchor, the backend saves a `video_records` row with camera ID, start and end times, CID, segment hash, and transaction hash.
7. The local temp file is deleted only after IPFS upload, anchoring, and the database write succeed. Failed segments stay on disk for retry.

If FFmpeg exits unexpectedly, ingest restarts it up to a cap (default 10). After the cap, the camera is marked offline with reason `ingest_failed`.

The dashboard **Online** / **Offline** badge reports stream reachability, or an earlier ingest stop. It does not mean a segment is being recorded at that moment.

## Integrity verification

Watch and Download both call the authenticated API. Integrity verification is tamper detection against the data registered on the blockchain. The backend verifies each overlapping segment before serving media:

1. Load the PostgreSQL record for the camera and time window.
2. Read the on-chain anchor with `getSegment`.
3. Compare camera ID, start and end times, CID, and segment hash with the database row.
4. Retrieve the file from IPFS through the configured gateway.
5. Compare the file’s SHA-256 hash with the on-chain hash.

A mismatch with the registered blockchain data is reported as tampering. A segment is served only when those checks succeed. Tampered, missing, unavailable, or failed segments are not played. Download returns only verified portions. If no segment in the requested range is verified, nothing is saved.

The camera page has no separate Verify button. The browser plays or saves the file returned by the API. Each playback or download verification also writes an audit row.

## Repository structure

| Path | Role |
| --- | --- |
| `frontend/` | Next.js dashboard. See [`frontend/README.md`](frontend/README.md). |
| `backend/` | FastAPI API, recording scripts, migrations, and tests. See [`backend/README.md`](backend/README.md). |
| `contracts/` | Hardhat 3 project and `Datachain.sol`. See [`contracts/README.md`](contracts/README.md). |
| `docs/` | Project notes, including [`docs/PLAIN_LANGUAGE_TECHNOLOGY.md`](docs/PLAIN_LANGUAGE_TECHNOLOGY.md). |
| `docker-compose.yml` | Local PostgreSQL. |
| `.github/workflows/ci.yml` | Lint, format, build, backend tests, and contract tests. |

## Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) or Docker Engine with Compose, for PostgreSQL
- **Node.js 22+** and npm, for the frontend and Hardhat 3 contracts
- **Python 3.11+**
- **FFmpeg** and **ffprobe** on `PATH` ([download](https://ffmpeg.org/download.html)), for recording, segment checks, and multi-segment download
- A [Pinata](https://www.pinata.cloud/) JWT with pinning permission, for IPFS upload
- A Polygon Amoy RPC URL and a funded **testnet** wallet that will own the contract

Never commit real JWTs, private keys, or production database URLs.

## Environment configuration

Copy the example files and fill in local values:

```bash
cp backend/.env.example backend/.env
cp contracts/.env.example contracts/.env
```

`frontend/.env.local` is optional. If `NEXT_PUBLIC_API_URL` is unset, the Next.js dev server proxies `/api/*` to `http://127.0.0.1:8000`.

### Backend (`backend/.env`)

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL URL. Local default: `postgresql+psycopg://datachain:datachain_dev@localhost:5432/datachain` |
| `JWT_SECRET_KEY` | Required. The API exits at startup if this is missing or blank. |
| `PINATA_JWT` | Required for recording and IPFS upload. |
| `DATACHAIN_CONTRACT_ADDRESS` | Address printed by the contract deploy command. |
| `DATACHAIN_PRIVATE_KEY` | Owner wallet key used to send `anchorSegment`. `AMOY_PRIVATE_KEY` is accepted as a fallback. |
| `POLYGON_RPC_URL` | Optional. Defaults to `https://rpc-amoy.polygon.technology`. |
| `POLYGON_CHAIN_ID` | Optional. Defaults to `80002`. |
| `IPFS_GATEWAY` | Optional. Defaults to `https://gateway.pinata.cloud`. Used by the backend during verification. |

Optional settings such as JWT lifetime, CORS origins, Pinata timeout, and FFmpeg restart limits are listed in [`backend/.env.example`](backend/.env.example).

Generate a JWT secret with:

```bash
openssl rand -hex 32
```

### Contracts (`contracts/.env`)

| Variable | Purpose |
| --- | --- |
| `AMOY_RPC_URL` | Polygon Amoy RPC URL. |
| `AMOY_PRIVATE_KEY` | Testnet deployer key. The deployer becomes the contract owner. |

Hardhat reads these values from the environment. Load them in the shell before deploying, or use Hardhat configuration variables.

## Local installation and startup

Use four terminals after the one-time setup: database, API, recording supervisor, and frontend. Recording and verification also need a deployed contract.

### 1. Start PostgreSQL

From the repository root:

```bash
docker compose up -d
docker compose ps
```

Local development defaults:

- Host: `localhost`
- Port: `5432`
- Database: `datachain`
- User: `datachain`
- Password: `datachain_dev`

Stop the database with `docker compose down`. `docker compose down -v` also deletes the local volume.

### 2. Install and start the backend

macOS / Linux:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

Windows (PowerShell):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

Create `backend/.env` as described above, then apply migrations and start the API:

```bash
alembic upgrade head
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Health check: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health) should return `{"status":"ok"}`. OpenAPI docs are at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

### 3. Deploy the contract

Polygon Amoy is the intended network. Fund the deployer with Amoy POL, set `AMOY_RPC_URL` and `AMOY_PRIVATE_KEY`, then:

```bash
cd contracts
npm install
npm run compile
npm run deploy:amoy
```

Copy the printed address into `backend/.env` as `DATACHAIN_CONTRACT_ADDRESS`. Set `DATACHAIN_PRIVATE_KEY` to the same owner key. Restart the API after changing `.env`.

A local Hardhat node can be used instead of Amoy:

```bash
# terminal A
cd contracts
npx hardhat node

# terminal B
cd contracts
npm run deploy:local
```

For that local chain, set `POLYGON_RPC_URL=http://127.0.0.1:8545`, `POLYGON_CHAIN_ID=31337`, the printed contract address, and the private key of the Hardhat account that deployed the contract. Stopping the Hardhat node wipes that local chain.

### 4. Start the frontend

```bash
cd frontend
npm install
npm run dev
```

Open [http://127.0.0.1:3000](http://127.0.0.1:3000), register, and add a camera.

### 5. Start recording

The API does not start FFmpeg. From `backend/` with the virtual environment activated:

```bash
python scripts/ingest_camera.py --supervise
```

The supervisor records active cameras, picks up cameras that are added or restored, and stops recording when a camera is archived. Run one supervisor.

To record one camera or every currently active camera:

```bash
python scripts/ingest_camera.py --camera-id <camera-uuid>
python scripts/ingest_camera.py --all
```

To demonstrate ingest without a physical camera, serve a looping local MP4 and register that URL as the camera stream:

```bash
python scripts/live_camera.py --source /path/to/sample.mp4
```

The demo stream is `http://127.0.0.1:8090/live.mjpg`. Then start ingest as above.

On the camera page, choose a date and a saved start and end time, then **Watch**. After the player opens, **Download** saves the verified portions of that range.

## Tests

Backend tests use mocked Pinata and chain calls unless a test documents otherwise. Some tests skip when FFmpeg, ffprobe, or PostgreSQL is unavailable.

```bash
# Backend
cd backend
source .venv/bin/activate   # Windows: .\.venv\Scripts\Activate.ps1
pytest -q

# Optional lint
black --check .
flake8 .
```

```bash
# Frontend lint, format, and production build
cd frontend
npm run lint
npm run format:check
npm run build
```

Frontend unit tests use Node.js `node:test`. From `frontend/`:

```bash
node --experimental-strip-types --test "lib/*.test.ts" "components/*.test.ts"
```

```bash
# Contracts
cd contracts
npm run compile
npm test
```

GitHub Actions runs frontend lint, format check, and build; backend Black, Flake8, and Pytest; and contract compile and test. The live Amoy operator script `backend/scripts/amoy_e2e.py` is separate from `pytest` and needs testnet credentials.

## License

This project is licensed under the Apache License 2.0. See [`LICENSE`](LICENSE).
