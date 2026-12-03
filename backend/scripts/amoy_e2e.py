#!/usr/bin/env python3
"""Isolated Polygon Amoy end-to-end check for one video segment.

The live path is operator-run. It creates ``datachain_amoy`` when that
database is absent, applies Alembic, uploads one generated MP4, and
broadcasts one ``anchorSegment`` transaction. It does not drop that
database. ``preflight`` is read-only: no database is created and no
transaction is sent.

From ``backend/`` with the virtualenv:

    .venv/bin/python scripts/amoy_e2e.py preflight
    .venv/bin/python scripts/amoy_e2e.py run

``run`` reads the Amoy RPC URL and wallet key from ``contracts/.env`` and
overrides the process environment after ``backend/.env`` would have loaded.
It does not edit ``backend/.env``. Secrets are not printed.

A failed publish is not retried. ``/tmp/datachain-amoy-e2e/publish-started.json``
blocks another ``run`` until the operator removes it after inspection.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID, uuid4

from sqlalchemy.engine.url import make_url

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

CONTRACTS_ENV = REPO_ROOT / "contracts" / ".env"
BACKEND_ENV = BACKEND_ROOT / ".env"
WORK_ROOT = Path("/tmp/datachain-amoy-e2e")
LOCAL_DATABASE = "datachain_local"
AMOY_DATABASE = "datachain_amoy"
MAINTENANCE_DATABASE = "postgres"
AMOY_CHAIN_ID = 80002
CONTRACT_ADDRESS = "0x985a528c9ba52e5de8aa83bb2c9be6e6db5b2046"
EXPECTED_OWNER = "0x6E4C50e859a1fc673efce3e6C8Bf02B81db78C51"
OWNER_CALL_DATA = "0x8da5cb5b"
MIN_BALANCE_WEI = 50_000_000_000_000_000
SEGMENT_SECONDS = 60
TEST_EMAIL = "amoy-e2e@localhost"
TEST_CAMERA_NAME = "Amoy end-to-end"
TEST_STREAM_URL = "rtsp://192.0.2.55/amoy-e2e"
TEST_PASSWORD = "AmoyE2e-test-only"
MARKER_NAME = "publish-started.json"
TIMELINE_CSV = "segments_run.csv"
FINGERPRINT_TABLES = (
    ("users", "created_at"),
    ("cameras", "created_at"),
    ("video_records", "created_at"),
    ("verification_attempts", "created_at"),
    ("verification_attempt_minutes", "started_at"),
)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

logger = logging.getLogger(__name__)


class SafetyError(RuntimeError):
    """The isolated run refused to continue."""


@dataclass(frozen=True)
class Materials:
    """Connection material for one process. Secrets are excluded from repr."""

    local_database_url: str
    amoy_database_url: str
    admin_database_url: str
    rpc_url: str
    private_key: str
    pinata_present: bool
    local_database_name: str
    rpc_host: str

    def __repr__(self) -> str:
        return (
            "Materials("
            f"database={self.local_database_name}, rpc_host={self.rpc_host}, "
            f"pinata_present={self.pinata_present})"
        )

    def secret_values(self) -> list[str]:
        values = [
            self.private_key,
            self.local_database_url,
            self.amoy_database_url,
            self.admin_database_url,
            self.rpc_url,
        ]
        password = make_url(self.local_database_url).password
        if password:
            values.append(password)
        pinata = os.environ.get("PINATA_JWT", "").strip()
        if pinata:
            values.append(pinata)
        return [value for value in values if len(value) >= 8]


@dataclass(frozen=True)
class TableFingerprint:
    count: int
    id_md5: str
    latest: str | None


@dataclass(frozen=True)
class DatabaseFingerprint:
    database: str
    alembic_version: str
    tables: dict[str, TableFingerprint]


@dataclass(frozen=True)
class ChainObservation:
    chain_id: int | None = None
    bytecode_bytes: int = 0
    owner: str | None = None
    signer: str | None = None
    balance_wei: int | None = None
    error: str | None = None


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class Report:
    command: str
    passed: bool
    checks: list[Check]
    public: dict[str, str]


@dataclass(frozen=True)
class PreparedSegment:
    path: Path
    camera_id: UUID
    started_at: datetime
    ended_at: datetime
    file_start: float
    file_duration: float


@dataclass(frozen=True)
class TimelineAssessment:
    ok: bool
    detail: str
    started_at: datetime | None = None
    ended_at: datetime | None = None
    reference_kind: str | None = None


@dataclass(frozen=True)
class PublishResult:
    ok: bool
    detail: str


@dataclass(frozen=True)
class VerifyOutcome:
    ok: bool
    detail: str
    tx: str | None = None
    cid: str | None = None
    segment_hash: str | None = None


def scrub(text: str, secrets: Sequence[str]) -> str:
    """Remove known secret values from text that may be printed."""
    redacted = text
    for secret in secrets:
        if len(secret) >= 8:
            redacted = redacted.replace(secret, "[redacted]")
    return redacted


class SecretFilter(logging.Filter):
    """Redact known secrets if a library includes them in a log line."""

    def __init__(self, secrets: Sequence[str]) -> None:
        super().__init__()
        self._secrets = [secret for secret in secrets if len(secret) >= 8]

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = scrub(message, self._secrets)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        raise SafetyError(f"Missing environment file: {path.name}")
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export ") :]
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def database_name(url: str) -> str:
    name = make_url(url).database
    if not name:
        raise SafetyError("Database URL has no database name")
    return name


def replace_database(url: str, database: str) -> str:
    if database not in {AMOY_DATABASE, MAINTENANCE_DATABASE}:
        raise SafetyError("Refusing to build a URL for that database name")
    updated = make_url(url).set(database=database)
    return updated.render_as_string(hide_password=False)


def public_database_target(url: str) -> str:
    parsed = make_url(url)
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.host or ''}{port}/{parsed.database}"


def load_materials(
    contracts_env: Path = CONTRACTS_ENV,
    backend_env: Path = BACKEND_ENV,
) -> Materials:
    contracts = parse_env_file(contracts_env)
    backend = parse_env_file(backend_env)
    local_url = backend.get("DATABASE_URL", "").strip()
    if not local_url:
        raise SafetyError("DATABASE_URL is empty")
    local_name = database_name(local_url)
    if local_name != LOCAL_DATABASE:
        raise SafetyError("Backend database is not datachain_local")
    rpc_url = contracts.get("AMOY_RPC_URL", "").strip()
    host = urlparse(rpc_url).hostname or ""
    if not host:
        raise SafetyError("AMOY_RPC_URL is missing a host")
    if host in LOCAL_HOSTS:
        raise SafetyError("AMOY_RPC_URL points at a local host")
    private_key = contracts.get("AMOY_PRIVATE_KEY", "").strip()
    if len(private_key) < 64:
        raise SafetyError("AMOY_PRIVATE_KEY is missing")
    return Materials(
        local_database_url=local_url,
        amoy_database_url=replace_database(local_url, AMOY_DATABASE),
        admin_database_url=replace_database(local_url, MAINTENANCE_DATABASE),
        rpc_url=rpc_url,
        private_key=private_key,
        pinata_present=bool(backend.get("PINATA_JWT", "").strip()),
        local_database_name=local_name,
        rpc_host=host,
    )


def apply_overrides(materials: Materials, *, backend_env: Path = BACKEND_ENV) -> None:
    """Point this process at Amoy. Existing values win over backend/.env."""
    os.environ["DATABASE_URL"] = materials.amoy_database_url
    os.environ["POLYGON_RPC_URL"] = materials.rpc_url
    os.environ["POLYGON_CHAIN_ID"] = str(AMOY_CHAIN_ID)
    os.environ["DATACHAIN_CONTRACT_ADDRESS"] = CONTRACT_ADDRESS
    os.environ["DATACHAIN_PRIVATE_KEY"] = materials.private_key
    from dotenv import load_dotenv

    load_dotenv(backend_env, override=False)


def restore_environment(snapshot: dict[str, str | None]) -> None:
    for key, value in snapshot.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def environment_snapshot(keys: Sequence[str]) -> dict[str, str | None]:
    return {key: os.environ.get(key) for key in keys}


OVERRIDE_KEYS = (
    "DATABASE_URL",
    "POLYGON_RPC_URL",
    "POLYGON_CHAIN_ID",
    "DATACHAIN_CONTRACT_ADDRESS",
    "DATACHAIN_PRIVATE_KEY",
    "PINATA_JWT",
)


def assert_isolated(path: Path, backend_root: Path = BACKEND_ROOT) -> None:
    resolved = path.resolve()
    root = backend_root.resolve()
    temp = (root / "temp").resolve()
    if resolved == root or resolved.is_relative_to(root):
        raise SafetyError("Segment directory is inside the backend tree")
    if resolved == temp or resolved.is_relative_to(temp):
        raise SafetyError("Segment directory is inside backend/temp")


def assert_process_targets_amoy(materials: Materials) -> None:
    if os.environ.get("POLYGON_CHAIN_ID") != str(AMOY_CHAIN_ID):
        raise SafetyError("Process chain id is not 80002")
    configured = os.environ.get("DATACHAIN_CONTRACT_ADDRESS", "")
    if configured.lower() != CONTRACT_ADDRESS.lower():
        raise SafetyError("Process contract is not the Amoy contract")
    if os.environ.get("POLYGON_RPC_URL") != materials.rpc_url:
        raise SafetyError("Process RPC is not the Amoy RPC")
    if database_name(os.environ.get("DATABASE_URL", "")) != AMOY_DATABASE:
        raise SafetyError("Process database is not datachain_amoy")
    if os.environ.get("DATACHAIN_PRIVATE_KEY") != materials.private_key:
        raise SafetyError("Process signer key is not the Amoy key")


def ffmpeg_testsrc_command(destination: Path) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=320x240:rate=25",
        "-t",
        str(SEGMENT_SECONDS),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-an",
        "-movflags",
        "+faststart",
        str(destination),
    ]


def write_closed_segment_timeline(
    directory: Path,
    filename: str,
    *,
    media_start: float,
    media_end: float,
) -> None:
    if Path(filename).name != filename:
        raise SafetyError("Segment filename must be a single path component")
    csv_path = directory / TIMELINE_CSV
    csv_path.write_text(
        f"{filename},{media_start:.6f},{media_end:.6f}\n",
        encoding="utf-8",
    )
    (directory / f"{TIMELINE_CSV}.closed").write_text("", encoding="utf-8")


def assess_prepared_segment(
    path: Path,
    *,
    camera_id: UUID,
    file_start: float,
    file_duration: float,
) -> TimelineAssessment:
    """Check the MP4, CSV, and closed marker with the ingest timeline resolver."""
    from app.services.segment_identity import parse_segment_path
    from app.services.segment_integrity import mp4_has_ftyp_and_moov
    from app.services.segment_timeline import (
        SegmentTimelineNotReady,
        SegmentTimelinePermanentError,
        resolve_segment_utc_window,
    )
    from app.services.chain_anchor import unix_uint64

    if not path.is_file():
        return TimelineAssessment(False, "Segment file is absent")
    if not mp4_has_ftyp_and_moov(path):
        return TimelineAssessment(False, "Segment is not a complete MP4")
    closed = path.parent / f"{TIMELINE_CSV}.closed"
    if not closed.is_file():
        return TimelineAssessment(False, "Closed marker is absent")
    try:
        identity = parse_segment_path(path, duration_seconds=SEGMENT_SECONDS)
        window = resolve_segment_utc_window(
            path.parent,
            path.name,
            file_start_time=file_start,
            file_duration=file_duration,
        )
    except (SegmentTimelineNotReady, SegmentTimelinePermanentError, ValueError) as exc:
        return TimelineAssessment(False, str(exc))
    if identity.camera_id != camera_id:
        return TimelineAssessment(
            False, "Filename camera does not match the test camera"
        )
    if window.reference_kind != "single_segment":
        return TimelineAssessment(
            False,
            f"Timeline reference is {window.reference_kind}",
            window.started_at,
            window.ended_at,
            window.reference_kind,
        )
    if not 59 <= file_duration <= 61:
        return TimelineAssessment(
            False,
            f"Probed duration {file_duration:.3f} is outside 59–61 seconds",
            window.started_at,
            window.ended_at,
            window.reference_kind,
        )
    try:
        chain_ok = unix_uint64(window.ended_at) > unix_uint64(window.started_at)
    except Exception as exc:
        return TimelineAssessment(False, f"Chain window is invalid: {exc}")
    if not chain_ok:
        return TimelineAssessment(
            False,
            "Chain window collapses to one second",
            window.started_at,
            window.ended_at,
            window.reference_kind,
        )
    return TimelineAssessment(
        True,
        "Timeline resolver accepted the closed segment",
        window.started_at,
        window.ended_at,
        window.reference_kind,
    )


def compare_fingerprints(
    before: DatabaseFingerprint,
    after: DatabaseFingerprint,
) -> list[str]:
    diffs: list[str] = []
    if before.database != LOCAL_DATABASE or after.database != LOCAL_DATABASE:
        diffs.append("database")
    if before.alembic_version != after.alembic_version:
        diffs.append("alembic_version")
    for name, earlier in before.tables.items():
        later = after.tables.get(name)
        if later != earlier:
            diffs.append(name)
    return diffs


def fingerprint_public(fingerprint: DatabaseFingerprint) -> dict[str, str]:
    public = {
        "local_database": fingerprint.database,
        "local_alembic_version": fingerprint.alembic_version,
    }
    for name, table in fingerprint.tables.items():
        public[f"{name}_count"] = str(table.count)
        public[f"{name}_id_md5"] = table.id_md5
        public[f"{name}_latest"] = table.latest or ""
    return public


def chain_public(observation: ChainObservation) -> dict[str, str]:
    balance = ""
    if observation.balance_wei is not None:
        balance = f"{observation.balance_wei / 10**18:.6f}"
    return {
        "chain_id": "" if observation.chain_id is None else str(observation.chain_id),
        "contract": CONTRACT_ADDRESS,
        "bytecode_bytes": str(observation.bytecode_bytes),
        "owner": observation.owner or "",
        "signer": observation.signer or "",
        "balance_pol": balance,
    }


def gate_checks(
    materials: Materials,
    observation: ChainObservation,
    fingerprint: DatabaseFingerprint,
) -> list[Check]:
    checks = [
        Check(
            "local_database",
            fingerprint.database == LOCAL_DATABASE
            and materials.local_database_name == LOCAL_DATABASE,
            fingerprint.database,
        ),
        Check(
            "amoy_database_name",
            database_name(materials.amoy_database_url) == AMOY_DATABASE,
            AMOY_DATABASE,
        ),
        Check(
            "pinata_jwt_present",
            materials.pinata_present,
            "present" if materials.pinata_present else "missing",
        ),
    ]
    if observation.error:
        checks.append(Check("chain_rpc", False, observation.error))
        return checks
    checks.extend(
        [
            Check(
                "chain_id",
                observation.chain_id == AMOY_CHAIN_ID,
                str(observation.chain_id),
            ),
            Check(
                "bytecode",
                observation.bytecode_bytes > 0,
                f"{observation.bytecode_bytes} bytes",
            ),
            Check(
                "owner",
                (observation.owner or "").lower() == EXPECTED_OWNER.lower(),
                observation.owner or "",
            ),
            Check(
                "signer",
                (observation.signer or "").lower() == EXPECTED_OWNER.lower(),
                observation.signer or "",
            ),
            Check(
                "balance",
                observation.balance_wei is not None
                and observation.balance_wei >= MIN_BALANCE_WEI,
                chain_public(observation)["balance_pol"] or "unknown",
            ),
        ]
    )
    return checks


def _passed(checks: Sequence[Check]) -> bool:
    return all(check.ok for check in checks)


def expected_alembic_head(backend_root: Path = BACKEND_ROOT) -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    head = ScriptDirectory.from_config(config).get_current_head()
    if not head:
        raise SafetyError("Alembic has no single head revision")
    return head


def _require_amoy_url(url: str) -> None:
    if database_name(url) != AMOY_DATABASE:
        raise SafetyError("Refusing to use a database other than datachain_amoy")


def _require_local_url(url: str) -> None:
    if database_name(url) != LOCAL_DATABASE:
        raise SafetyError(
            "Refusing to fingerprint a database other than datachain_local"
        )


def _require_admin_url(url: str) -> None:
    if database_name(url) != MAINTENANCE_DATABASE:
        raise SafetyError("Maintenance connection must use the postgres database")


def fingerprint_database(url: str) -> DatabaseFingerprint:
    """Read counts and id hashes. The connection is rolled back."""
    from sqlalchemy import create_engine, text

    _require_local_url(url)
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            current = connection.execute(text("SELECT current_database()")).scalar()
            version = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar()
            tables: dict[str, TableFingerprint] = {}
            for table, latest_column in FINGERPRINT_TABLES:
                if table not in {item[0] for item in FINGERPRINT_TABLES}:
                    raise SafetyError("Unexpected fingerprint table")
                query = (
                    "SELECT count(*)::bigint, "
                    "md5(coalesce(string_agg(id::text, ',' "
                    "ORDER BY id::text), '')), "
                    f"max({latest_column}) FROM {table}"
                )
                row = connection.execute(text(query)).one()
                latest = row[2]
                tables[table] = TableFingerprint(
                    count=int(row[0]),
                    id_md5=str(row[1]),
                    latest=latest.isoformat() if latest is not None else None,
                )
            connection.rollback()
    finally:
        engine.dispose()
    return DatabaseFingerprint(
        database=str(current),
        alembic_version=str(version),
        tables=tables,
    )


def amoy_database_exists(admin_url: str) -> bool:
    from sqlalchemy import create_engine, text

    _require_admin_url(admin_url)
    engine = create_engine(admin_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            found = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": AMOY_DATABASE},
            ).scalar()
            connection.rollback()
    finally:
        engine.dispose()
    return found is not None


def create_amoy_database(admin_url: str) -> None:
    from sqlalchemy import create_engine

    _require_admin_url(admin_url)
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("CREATE DATABASE datachain_amoy")
    finally:
        engine.dispose()


def migrate_amoy(amoy_url: str, secrets: Sequence[str]) -> None:
    _require_amoy_url(amoy_url)
    env = os.environ.copy()
    for key in (
        "DATACHAIN_PRIVATE_KEY",
        "AMOY_PRIVATE_KEY",
        "PINATA_JWT",
        "JWT_SECRET_KEY",
    ):
        env.pop(key, None)
    env["DATABASE_URL"] = amoy_url
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = scrub(completed.stderr or completed.stdout, secrets)
        raise SafetyError(f"Alembic upgrade failed: {detail}")


def amoy_identity(amoy_url: str) -> tuple[str, str]:
    from sqlalchemy import create_engine, text

    _require_amoy_url(amoy_url)
    engine = create_engine(amoy_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            current = connection.execute(text("SELECT current_database()")).scalar()
            version = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar()
            connection.rollback()
    finally:
        engine.dispose()
    return str(current), str(version)


def ensure_test_camera(session: object) -> UUID:
    """Insert the Amoy test user and camera when they are not already present."""
    import app.models  # noqa: F401
    from app.models.camera import Camera
    from app.models.user import User
    from app.security.password import hash_password

    user = session.query(User).filter(User.email == TEST_EMAIL).one_or_none()
    if user is None:
        user = User(email=TEST_EMAIL, password_hash=hash_password(TEST_PASSWORD))
        session.add(user)
        session.flush()
    camera = (
        session.query(Camera)
        .filter(Camera.user_id == user.id, Camera.name == TEST_CAMERA_NAME)
        .one_or_none()
    )
    if camera is not None:
        if camera.deleted_at is not None:
            raise SafetyError("Test camera is archived")
        session.commit()
        return camera.id
    camera = Camera(
        id=uuid4(),
        user_id=user.id,
        name=TEST_CAMERA_NAME,
        stream_url=TEST_STREAM_URL,
        location="amoy-e2e",
    )
    session.add(camera)
    session.commit()
    return camera.id


def seed_amoy(amoy_url: str) -> UUID:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.models  # noqa: F401

    _require_amoy_url(amoy_url)
    engine = create_engine(amoy_url, pool_pre_ping=True)
    try:
        session = sessionmaker(bind=engine)()
        try:
            return ensure_test_camera(session)
        finally:
            session.close()
    finally:
        engine.dispose()


def video_record_count(amoy_url: str, camera_id: UUID) -> int:
    from sqlalchemy import create_engine, text

    _require_amoy_url(amoy_url)
    engine = create_engine(amoy_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            count = connection.execute(
                text(
                    "SELECT count(*) FROM video_records " "WHERE camera_id = :camera_id"
                ),
                {"camera_id": str(camera_id)},
            ).scalar()
            connection.rollback()
    finally:
        engine.dispose()
    return int(count or 0)


def observe_chain(materials: Materials) -> ChainObservation:
    from eth_account import Account
    from web3 import Web3

    try:
        from web3.middleware import ExtraDataToPOAMiddleware
    except ImportError:  # web3 < 6.14
        from web3.middleware import geth_poa_middleware as ExtraDataToPOAMiddleware

    try:
        web3 = Web3(
            Web3.HTTPProvider(materials.rpc_url, request_kwargs={"timeout": 30})
        )
        web3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
        chain_id = int(web3.eth.chain_id)
        checksum = Web3.to_checksum_address(CONTRACT_ADDRESS)
        code = web3.eth.get_code(checksum)
        owner_raw = web3.eth.call({"to": checksum, "data": OWNER_CALL_DATA})
        owner = Web3.to_checksum_address(owner_raw[-20:])
        signer = Account.from_key(materials.private_key).address
        balance = int(web3.eth.get_balance(signer))
    except Exception as exc:
        return ChainObservation(error=scrub(str(exc), materials.secret_values()))
    return ChainObservation(
        chain_id=chain_id,
        bytecode_bytes=len(code),
        owner=owner,
        signer=signer,
        balance_wei=balance,
    )


def generate_segment(camera_id: UUID, work_root: Path) -> PreparedSegment:
    from app.services.segment_identity import SEGMENT_TIME_FORMAT
    from app.services.segment_integrity import probe_video_timing

    directory = (work_root / str(camera_id)).resolve()
    assert_isolated(directory)
    directory.mkdir(parents=True, exist_ok=True)
    opened = datetime.now(timezone.utc).replace(microsecond=0)
    filename = f"{camera_id}_{opened.strftime(SEGMENT_TIME_FORMAT)}.mp4"
    destination = directory / filename
    completed = subprocess.run(
        ffmpeg_testsrc_command(destination),
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0 or not destination.is_file():
        detail = (completed.stderr or "").strip() or "FFmpeg failed"
        raise SafetyError(detail)
    file_start, file_duration = probe_video_timing(destination)
    write_closed_segment_timeline(
        directory,
        filename,
        media_start=0.0,
        media_end=file_start + file_duration,
    )
    assessment = assess_prepared_segment(
        destination,
        camera_id=camera_id,
        file_start=file_start,
        file_duration=file_duration,
    )
    if (
        not assessment.ok
        or assessment.started_at is None
        or assessment.ended_at is None
    ):
        raise SafetyError(assessment.detail)
    return PreparedSegment(
        path=destination,
        camera_id=camera_id,
        started_at=assessment.started_at,
        ended_at=assessment.ended_at,
        file_start=file_start,
        file_duration=file_duration,
    )


def anchor_state(
    materials: Materials, camera_id: UUID, started_at: datetime
) -> bool | None:
    """True when an anchor exists, False when it is absent, None when unread."""
    from app.services.chain_anchor import (
        ChainAnchorError,
        ChainAnchorNotFoundError,
        get_segment,
    )

    assert_process_targets_amoy(materials)
    try:
        get_segment(camera_id, started_at)
    except ChainAnchorNotFoundError:
        return False
    except ChainAnchorError:
        return None
    except Exception:
        return None
    return True


def publish_once(materials: Materials, segment: PreparedSegment) -> PublishResult:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.services.ingest_segment_processor import process_ingest_segment

    assert_process_targets_amoy(materials)
    _require_amoy_url(materials.amoy_database_url)
    engine = create_engine(materials.amoy_database_url, pool_pre_ping=True)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    try:
        ok = process_ingest_segment(
            segment.path,
            duration_seconds=SEGMENT_SECONDS,
            session_factory=factory,
        )
    except Exception as exc:
        return PublishResult(False, scrub(str(exc), materials.secret_values()))
    finally:
        engine.dispose()
    if ok:
        return PublishResult(True, "Segment processed once")
    return PublishResult(False, "Processor returned false; not retrying")


def diagnose_partial(materials: Materials, segment: PreparedSegment) -> str:
    from app.services.chain_anchor import ChainAnchorNotFoundError, get_segment

    parts = ["Publish did not finish. No further transaction will be sent."]
    try:
        count = video_record_count(materials.amoy_database_url, segment.camera_id)
        parts.append(f"amoy video_records for camera={count}")
    except Exception as exc:
        parts.append(scrub(f"database read failed: {exc}", materials.secret_values()))
    try:
        anchored = get_segment(segment.camera_id, segment.started_at)
        parts.append(f"on-chain anchor present cid={anchored.cid}")
    except ChainAnchorNotFoundError:
        parts.append("on-chain anchor absent")
    except Exception as exc:
        parts.append(scrub(f"chain read failed: {exc}", materials.secret_values()))
    return " ".join(parts)


def verify_published(materials: Materials, segment: PreparedSegment) -> VerifyOutcome:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from web3 import Web3

    from app.models.video_record import VideoRecord
    from app.services.chain_anchor import get_segment, unix_uint64
    from app.services.recording_verification import verify_recording_range

    try:
        from web3.middleware import ExtraDataToPOAMiddleware
    except ImportError:  # web3 < 6.14
        from web3.middleware import geth_poa_middleware as ExtraDataToPOAMiddleware

    assert_process_targets_amoy(materials)
    _require_amoy_url(materials.amoy_database_url)
    verify_dir = (WORK_ROOT / "verify-download").resolve()
    assert_isolated(verify_dir)
    engine = create_engine(materials.amoy_database_url, pool_pre_ping=True)
    session = sessionmaker(bind=engine)()
    try:
        rows = (
            session.query(VideoRecord)
            .filter(VideoRecord.camera_id == segment.camera_id)
            .all()
        )
        if len(rows) != 1:
            return VerifyOutcome(False, f"amoy video_records={len(rows)}")
        row = rows[0]
        if not row.tx_hash or not row.ipfs_cid or not row.segment_hash:
            return VerifyOutcome(False, "Saved row is missing a public identifier")
        anchored = get_segment(segment.camera_id, row.started_at)
        metadata_ok = (
            anchored.camera_id == segment.camera_id
            and unix_uint64(anchored.started_at) == unix_uint64(row.started_at)
            and unix_uint64(anchored.ended_at) == unix_uint64(row.ended_at)
            and anchored.cid == row.ipfs_cid
            and anchored.segment_hash.lower() == row.segment_hash.lower()
        )
        web3 = Web3(
            Web3.HTTPProvider(materials.rpc_url, request_kwargs={"timeout": 30})
        )
        web3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
        receipt = web3.eth.get_transaction_receipt(row.tx_hash)
        receipt_ok = (
            int(receipt["status"]) == 1
            and str(receipt["to"]).lower() == CONTRACT_ADDRESS.lower()
            and str(receipt["from"]).lower() == EXPECTED_OWNER.lower()
        )
        verification = verify_recording_range(
            session,
            segment.camera_id,
            row.started_at,
            row.ended_at,
            work_dir=verify_dir,
        )
        verified = (
            verification.overall == "verified"
            and len(verification.eligible) == 1
            and metadata_ok
            and receipt_ok
        )
        detail = (
            f"verify={verification.overall} receipt_status={int(receipt['status'])}"
        )
        return VerifyOutcome(
            verified,
            detail,
            tx=row.tx_hash,
            cid=row.ipfs_cid,
            segment_hash=row.segment_hash,
        )
    except Exception as exc:
        return VerifyOutcome(False, scrub(str(exc), materials.secret_values()))
    finally:
        session.close()
        engine.dispose()


class RealIO:
    """Live PostgreSQL, RPC, FFmpeg, and ingest calls."""

    def fingerprint(self, materials: Materials) -> DatabaseFingerprint:
        return fingerprint_database(materials.local_database_url)

    def observe_chain(self, materials: Materials) -> ChainObservation:
        return observe_chain(materials)

    def amoy_database_exists(self, materials: Materials) -> bool:
        return amoy_database_exists(materials.admin_database_url)

    def create_database(self, materials: Materials) -> None:
        create_amoy_database(materials.admin_database_url)

    def migrate(self, materials: Materials) -> None:
        migrate_amoy(materials.amoy_database_url, materials.secret_values())

    def alembic_head(self) -> str:
        return expected_alembic_head()

    def database_identity(self, materials: Materials) -> tuple[str, str]:
        return amoy_identity(materials.amoy_database_url)

    def seed(self, materials: Materials) -> UUID:
        return seed_amoy(materials.amoy_database_url)

    def video_record_count(self, materials: Materials, camera_id: UUID) -> int:
        return video_record_count(materials.amoy_database_url, camera_id)

    def generate_segment(self, camera_id: UUID, work_root: Path) -> PreparedSegment:
        return generate_segment(camera_id, work_root)

    def anchor_exists(
        self,
        materials: Materials,
        camera_id: UUID,
        started_at: datetime,
    ) -> bool | None:
        return anchor_state(materials, camera_id, started_at)

    def publish(self, materials: Materials, segment: PreparedSegment) -> PublishResult:
        return publish_once(materials, segment)

    def diagnose(self, materials: Materials, segment: PreparedSegment) -> str:
        return diagnose_partial(materials, segment)

    def verify(self, materials: Materials, segment: PreparedSegment) -> VerifyOutcome:
        return verify_published(materials, segment)


def _report(
    command: str,
    checks: list[Check],
    public: dict[str, str],
) -> Report:
    return Report(command, _passed(checks), checks, public)


def command_preflight(materials: Materials, io: object) -> Report:
    """Read chain and local database state. Do not create a database."""
    checks: list[Check] = []
    public: dict[str, str] = {"rpc_host": materials.rpc_host}
    try:
        fingerprint = io.fingerprint(materials)  # type: ignore[attr-defined]
    except Exception as exc:
        checks.append(
            Check("local_database", False, scrub(str(exc), materials.secret_values()))
        )
        return _report("preflight", checks, public)
    public.update(fingerprint_public(fingerprint))
    try:
        observation = io.observe_chain(materials)  # type: ignore[attr-defined]
    except Exception as exc:
        observation = ChainObservation(error=scrub(str(exc), materials.secret_values()))
    checks.extend(gate_checks(materials, observation, fingerprint))
    public.update(chain_public(observation))
    try:
        exists = bool(io.amoy_database_exists(materials))  # type: ignore[attr-defined]
    except Exception as exc:
        checks.append(
            Check(
                "amoy_database",
                False,
                scrub(str(exc), materials.secret_values()),
            )
        )
        return _report("preflight", checks, public)
    public["amoy_database_present"] = "true" if exists else "false"
    checks.append(
        Check(
            "amoy_database",
            True,
            "present" if exists else "absent",
        )
    )
    return _report("preflight", checks, public)


def _marker_path(work_root: Path) -> Path:
    return work_root / MARKER_NAME


def _write_marker(work_root: Path, segment: PreparedSegment) -> None:
    assert_isolated(work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    payload = {
        "camera_id": str(segment.camera_id),
        "segment": segment.path.name,
        "started_at": segment.started_at.isoformat(),
    }
    _marker_path(work_root).write_text(json.dumps(payload), encoding="utf-8")


def command_run(materials: Materials, io: object, *, work_root: Path) -> Report:
    """Create the isolated database if needed and publish one segment."""
    secrets = materials.secret_values()
    public: dict[str, str] = {"rpc_host": materials.rpc_host}
    try:
        before = io.fingerprint(materials)  # type: ignore[attr-defined]
    except Exception as exc:
        return _report(
            "run",
            [Check("local_database", False, scrub(str(exc), secrets))],
            public,
        )
    public.update(
        {f"before_{key}": value for key, value in fingerprint_public(before).items()}
    )
    try:
        checks, body_public = _run_body(
            materials, io, work_root=work_root, before=before
        )
        public.update(body_public)
    except Exception as exc:
        checks = [Check("run", False, scrub(str(exc), secrets))]
    try:
        after = io.fingerprint(materials)  # type: ignore[attr-defined]
    except Exception as exc:
        checks.append(Check("local_fingerprint", False, scrub(str(exc), secrets)))
        return _report("run", checks, public)
    diffs = compare_fingerprints(before, after)
    checks.append(
        Check(
            "local_fingerprint",
            not diffs,
            "unchanged" if not diffs else "changed: " + ", ".join(diffs),
        )
    )
    public["fingerprint_match"] = "true" if not diffs else "false"
    public["after_video_records_count"] = str(after.tables["video_records"].count)
    return _report("run", checks, public)


def _run_body(
    materials: Materials,
    io: object,
    *,
    work_root: Path,
    before: DatabaseFingerprint,
) -> tuple[list[Check], dict[str, str]]:
    secrets = materials.secret_values()
    checks: list[Check] = []
    public: dict[str, str] = {}
    try:
        observation = io.observe_chain(materials)  # type: ignore[attr-defined]
    except Exception as exc:
        observation = ChainObservation(error=scrub(str(exc), secrets))
    checks.extend(gate_checks(materials, observation, before))
    public.update(chain_public(observation))
    if not _passed(checks):
        return checks, public
    try:
        assert_isolated(work_root)
    except SafetyError as exc:
        checks.append(Check("work_dir", False, str(exc)))
        return checks, public
    if _marker_path(work_root).is_file():
        checks.append(
            Check(
                "publish_guard",
                False,
                "A previous publish started. Remove the marker only after inspection.",
            )
        )
        return checks, public
    try:
        exists = bool(io.amoy_database_exists(materials))  # type: ignore[attr-defined]
        if not exists:
            io.create_database(materials)  # type: ignore[attr-defined]
        io.migrate(materials)  # type: ignore[attr-defined]
        current, version = io.database_identity(materials)  # type: ignore[attr-defined]
        head = io.alembic_head()  # type: ignore[attr-defined]
    except Exception as exc:
        checks.append(Check("amoy_database", False, scrub(str(exc), secrets)))
        return checks, public
    identity_ok = current == AMOY_DATABASE and version == head
    checks.append(Check("amoy_identity", identity_ok, f"{current} {version}"))
    public["amoy_database"] = current
    public["amoy_alembic_version"] = version
    if not identity_ok:
        return checks, public
    try:
        camera_id = io.seed(materials)  # type: ignore[attr-defined]
        record_count = io.video_record_count(  # type: ignore[attr-defined]
            materials,
            camera_id,
        )
        count = int(record_count)
    except Exception as exc:
        checks.append(Check("seed", False, scrub(str(exc), secrets)))
        return checks, public
    public["camera_id"] = str(camera_id)
    if count:
        checks.append(
            Check(
                "existing_evidence",
                False,
                f"Camera already has {count} video record(s); not publishing",
            )
        )
        return checks, public
    try:
        segment = io.generate_segment(  # type: ignore[attr-defined]
            camera_id,
            work_root,
        )
    except Exception as exc:
        checks.append(Check("segment", False, scrub(str(exc), secrets)))
        return checks, public
    public["segment"] = segment.path.name
    try:
        existing_anchor = io.anchor_exists(  # type: ignore[attr-defined]
            materials,
            camera_id,
            segment.started_at,
        )
    except Exception as exc:
        checks.append(Check("anchor_guard", False, scrub(str(exc), secrets)))
        return checks, public
    if existing_anchor is not False:
        checks.append(
            Check(
                "anchor_guard",
                False,
                "Anchor is already present or could not be read; not broadcasting",
            )
        )
        return checks, public
    _write_marker(work_root, segment)
    try:
        result = io.publish(materials, segment)  # type: ignore[attr-defined]
    except Exception as exc:
        result = PublishResult(False, scrub(str(exc), secrets))
    checks.append(Check("publish", result.ok, result.detail))
    if not result.ok:
        try:
            detail = io.diagnose(materials, segment)  # type: ignore[attr-defined]
        except Exception as exc:
            detail = scrub(str(exc), secrets)
        checks.append(Check("partial", False, detail))
        return checks, public
    try:
        verified = io.verify(materials, segment)  # type: ignore[attr-defined]
    except Exception as exc:
        checks.append(Check("verify", False, scrub(str(exc), secrets)))
        return checks, public
    checks.append(Check("verify", verified.ok, verified.detail))
    public["tx"] = verified.tx or ""
    public["cid"] = verified.cid or ""
    public["segment_hash"] = verified.segment_hash or ""
    return checks, public


def emit(report: Report) -> None:
    print("PASS" if report.passed else "FAIL")
    print(f"command={report.command}")
    for check in report.checks:
        state = "ok" if check.ok else "FAIL"
        print(f"{state} {check.name}: {check.detail}")
    for key in sorted(report.public):
        print(f"{key}={report.public[key]}")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Isolated Polygon Amoy integration check. "
            "preflight is read-only. run publishes one segment "
            "and keeps datachain_amoy."
        )
    )
    parser.add_argument(
        "command",
        choices=("preflight", "run"),
        help=(
            "preflight reads chain and datachain_local. "
            "run performs the one-segment test."
        ),
    )
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    *,
    loader: object | None = None,
    io: object | None = None,
    work_root: Path = WORK_ROOT,
    backend_env: Path = BACKEND_ENV,
) -> int:
    args = parse_args(argv)
    load = loader if loader is not None else load_materials
    materials = load()
    effects = io if io is not None else RealIO()
    snapshot = environment_snapshot(OVERRIDE_KEYS)
    secret_filter: SecretFilter | None = None
    try:
        if args.command == "run":
            apply_overrides(materials, backend_env=backend_env)
        secret_filter = SecretFilter(materials.secret_values())
        logging.getLogger().addFilter(secret_filter)
        if args.command == "run":
            report = command_run(materials, effects, work_root=work_root)
        else:
            report = command_preflight(materials, effects)
    finally:
        if secret_filter is not None:
            logging.getLogger().removeFilter(secret_filter)
        restore_environment(snapshot)
    emit(report)
    return 0 if report.passed else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raise SystemExit(main())
