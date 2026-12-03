"""Mocked safety checks for the isolated Amoy end-to-end script.

These tests do not create a database, upload to IPFS, or broadcast a transaction.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models.camera import Camera
from app.models.user import User

import app.models as _models  # noqa: F401

CAMERA_ID = UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
OWNER = "0x6E4C50e859a1fc673efce3e6C8Bf02B81db78C51"
CONTRACT = "0x985a528c9ba52e5de8aa83bb2c9be6e6db5b2046"
AMOY_KEY = "0x" + "11" * 32
LOCAL_KEY = "0x" + "22" * 32
STARTED = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


def _load():
    path = Path(__file__).resolve().parents[1] / "scripts" / "amoy_e2e.py"
    spec = importlib.util.spec_from_file_location("amoy_e2e", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["amoy_e2e"] = module
    spec.loader.exec_module(module)
    return module


amoy = _load()


def _box(box_type: bytes, payload: bytes) -> bytes:
    size = 8 + len(payload)
    return size.to_bytes(4, "big") + box_type + payload


def _minimal_mp4() -> bytes:
    ftyp = _box(b"ftyp", b"isom" + (0).to_bytes(4, "big") + b"isom")
    moov = _box(b"moov", b"")
    return ftyp + moov


def materials(**overrides) -> object:
    values = {
        "local_database_url": (
            "postgresql+psycopg://datachain:secret-db-pass"
            "@localhost:5432/datachain_local"
        ),
        "amoy_database_url": (
            "postgresql+psycopg://datachain:secret-db-pass"
            "@localhost:5432/datachain_amoy"
        ),
        "admin_database_url": (
            "postgresql+psycopg://datachain:secret-db-pass@localhost:5432/postgres"
        ),
        "rpc_url": "https://rpc.example.test/secret-token",
        "private_key": AMOY_KEY,
        "pinata_present": True,
        "local_database_name": "datachain_local",
        "rpc_host": "rpc.example.test",
    }
    values.update(overrides)
    return amoy.Materials(**values)


def fingerprint(video_records: int = 943) -> object:
    tables = {
        name: amoy.TableFingerprint(count=0, id_md5="abc", latest=None)
        for name, _column in amoy.FINGERPRINT_TABLES
    }
    tables["video_records"] = amoy.TableFingerprint(
        count=video_records,
        id_md5="f8f95290a0a53ac5806f5e60acb46310",
        latest="2026-12-03T09:47:35.737300+00:00",
    )
    return amoy.DatabaseFingerprint(
        database="datachain_local",
        alembic_version="20261118_000006",
        tables=tables,
    )


def observation(**overrides) -> object:
    values = {
        "chain_id": 80002,
        "bytecode_bytes": 2145,
        "owner": OWNER,
        "signer": OWNER,
        "balance_wei": 10**18,
        "error": None,
    }
    values.update(overrides)
    return amoy.ChainObservation(**values)


def _segment(tmp_path: Path) -> object:
    path = tmp_path / f"{CAMERA_ID}_20261203T120000Z.mp4"
    path.write_bytes(b"mp4")
    return amoy.PreparedSegment(
        path=path,
        camera_id=CAMERA_ID,
        started_at=STARTED,
        ended_at=STARTED + timedelta(seconds=60),
        file_start=0.0,
        file_duration=60.0,
    )


class FakeIO:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.chain = observation()
        self.records = fingerprint()
        self.records_after = None
        self.database_present = False
        self.identity = ("datachain_amoy", "20261118_000006")
        self.head = "20261118_000006"
        self.video_count = 0
        self.anchor: bool | None = False
        self.publish_result = amoy.PublishResult(True, "Segment processed once")
        self.verify_result = amoy.VerifyOutcome(
            True,
            "verified",
            tx="0x" + "ab" * 32,
            cid="bafyteste2e",
            segment_hash="cd" * 32,
        )
        self.publish_error = False

    def fingerprint(self, _materials: object) -> object:
        self.calls.append("fingerprint")
        if self.records_after is not None and self.calls.count("fingerprint") > 1:
            return self.records_after
        return self.records

    def observe_chain(self, _materials: object) -> object:
        self.calls.append("observe_chain")
        return self.chain

    def amoy_database_exists(self, _materials: object) -> bool:
        self.calls.append("amoy_database_exists")
        return self.database_present

    def create_database(self, _materials: object) -> None:
        self.calls.append("create_database")
        raise AssertionError("create_database was called")

    def migrate(self, _materials: object) -> None:
        self.calls.append("migrate")

    def alembic_head(self) -> str:
        self.calls.append("alembic_head")
        return self.head

    def database_identity(self, _materials: object) -> tuple[str, str]:
        self.calls.append("database_identity")
        return self.identity

    def seed(self, _materials: object) -> UUID:
        self.calls.append("seed")
        return CAMERA_ID

    def video_record_count(self, _materials: object, _camera_id: UUID) -> int:
        self.calls.append("video_record_count")
        return self.video_count

    def generate_segment(self, camera_id: UUID, work_root: Path) -> object:
        self.calls.append("generate_segment")
        return _segment(work_root)

    def anchor_exists(self, _materials: object, _camera_id: UUID, _started: datetime):
        self.calls.append("anchor_exists")
        return self.anchor

    def publish(self, _materials: object, _segment: object) -> object:
        self.calls.append("publish")
        if self.publish_error:
            raise RuntimeError(f"signer {AMOY_KEY} failed")
        return self.publish_result

    def diagnose(self, _materials: object, _segment: object) -> str:
        self.calls.append("diagnose")
        return "on-chain anchor absent"

    def verify(self, _materials: object, _segment: object) -> object:
        self.calls.append("verify")
        return self.verify_result


def _emitted(report: object) -> str:
    stream = []
    original = print

    def capture(*args, **kwargs) -> None:
        stream.append(" ".join(str(arg) for arg in args))

    builtins_print = capture
    import builtins

    saved = builtins.print
    builtins.print = builtins_print  # type: ignore[assignment]
    try:
        amoy.emit(report)
    finally:
        builtins.print = saved
    del original
    return "\n".join(stream)


def test_help_exits_without_loading_secrets() -> None:
    with pytest.raises(SystemExit) as caught:
        amoy.main(["--help"])
    assert caught.value.code == 0


def test_script_does_not_drop_the_isolated_database() -> None:
    source = Path(amoy.__file__).read_text(encoding="utf-8")
    assert "DROP DATABASE" not in source
    assert "drop database" not in source.lower()


def test_load_materials_keeps_secrets_out_of_the_public_repr(tmp_path: Path) -> None:
    contracts = tmp_path / "contracts.env"
    backend = tmp_path / "backend.env"
    contracts.write_text(
        "AMOY_RPC_URL=https://rpc.example.test/secret-token\n"
        f"AMOY_PRIVATE_KEY={AMOY_KEY}\n",
        encoding="utf-8",
    )
    backend.write_text(
        "DATABASE_URL=postgresql+psycopg://datachain:secret-db-pass"
        "@localhost:5432/datachain_local\n"
        "PINATA_JWT=jwt-secret-value\n",
        encoding="utf-8",
    )
    loaded = amoy.load_materials(contracts, backend)
    visible = repr(loaded)
    assert "secret-db-pass" not in visible
    assert "jwt-secret-value" not in visible
    assert AMOY_KEY not in visible
    assert "secret-token" not in visible
    assert loaded.rpc_host == "rpc.example.test"
    assert amoy.database_name(loaded.amoy_database_url) == "datachain_amoy"
    assert make_url(loaded.amoy_database_url).password == "secret-db-pass"


def test_load_materials_rejects_local_rpc_and_wrong_database(tmp_path: Path) -> None:
    contracts = tmp_path / "contracts.env"
    backend = tmp_path / "backend.env"
    contracts.write_text(
        f"AMOY_RPC_URL=http://127.0.0.1:8545\nAMOY_PRIVATE_KEY={AMOY_KEY}\n",
        encoding="utf-8",
    )
    backend.write_text(
        "DATABASE_URL=postgresql+psycopg://datachain:secret-db-pass"
        "@localhost:5432/datachain_local\nPINATA_JWT=jwt\n",
        encoding="utf-8",
    )
    with pytest.raises(amoy.SafetyError, match="local host"):
        amoy.load_materials(contracts, backend)
    contracts.write_text(
        "AMOY_RPC_URL=https://rpc.example.test/secret-token\n"
        f"AMOY_PRIVATE_KEY={AMOY_KEY}\n",
        encoding="utf-8",
    )
    backend.write_text(
        "DATABASE_URL=postgresql+psycopg://datachain:secret-db-pass"
        "@localhost:5432/datachain\nPINATA_JWT=jwt\n",
        encoding="utf-8",
    )
    with pytest.raises(amoy.SafetyError, match="datachain_local"):
        amoy.load_materials(contracts, backend)


def test_replace_database_refuses_to_target_the_local_name() -> None:
    url = "postgresql+psycopg://datachain:secret-db-pass@localhost:5432/datachain_local"
    with pytest.raises(amoy.SafetyError):
        amoy.replace_database(url, "datachain_local")


def test_apply_overrides_keep_amoy_ahead_of_backend_env(tmp_path: Path) -> None:
    backend = tmp_path / "backend.env"
    backend.write_text(
        "DATABASE_URL=postgresql+psycopg://datachain:secret-db-pass"
        "@localhost:5432/datachain_local\n"
        "POLYGON_RPC_URL=http://127.0.0.1:8545\n"
        "POLYGON_CHAIN_ID=31337\n"
        f"DATACHAIN_CONTRACT_ADDRESS=0x{'5f' * 20}\n"
        f"DATACHAIN_PRIVATE_KEY={LOCAL_KEY}\n"
        "PINATA_JWT=jwt-secret-value\n",
        encoding="utf-8",
    )
    snapshot = amoy.environment_snapshot(amoy.OVERRIDE_KEYS)
    os.environ.pop("PINATA_JWT", None)
    try:
        amoy.apply_overrides(materials(), backend_env=backend)
        assert amoy.database_name(os.environ["DATABASE_URL"]) == "datachain_amoy"
        assert os.environ["POLYGON_CHAIN_ID"] == "80002"
        assert os.environ["POLYGON_RPC_URL"].endswith("/secret-token")
        assert os.environ["DATACHAIN_CONTRACT_ADDRESS"] == CONTRACT
        _assert_secret(os.environ.get("DATACHAIN_PRIVATE_KEY", ""), AMOY_KEY, "signer")
        _assert_secret(os.environ.get("PINATA_JWT", ""), "jwt-secret-value", "pinata")
        amoy.assert_process_targets_amoy(materials())
    finally:
        amoy.restore_environment(snapshot)


def test_secret_filter_redacts_the_key() -> None:
    record = amoy.logging.LogRecord(
        name="test",
        level=amoy.logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="failed with %s",
        args=(AMOY_KEY,),
        exc_info=None,
    )
    assert amoy.SecretFilter([AMOY_KEY]).filter(record) is True
    assert AMOY_KEY not in record.getMessage()
    assert "[redacted]" in record.getMessage()


def test_preflight_is_read_only_and_passes_a_ready_chain() -> None:
    effects = FakeIO()
    report = amoy.command_preflight(materials(), effects)
    text = _emitted(report)
    assert report.passed is True
    assert "create_database" not in effects.calls
    assert "migrate" not in effects.calls
    assert "publish" not in effects.calls
    assert "generate_segment" not in effects.calls
    assert effects.calls.count("fingerprint") == 1
    assert "PASS" in text
    assert "secret-token" not in text
    assert "secret-db-pass" not in text
    assert AMOY_KEY not in text
    assert "video_records_count=943" in text
    assert "amoy_database_present=false" in text


@pytest.mark.parametrize(
    ("change", "failed"),
    [
        ({"chain_id": 31337}, "chain_id"),
        ({"bytecode_bytes": 0}, "bytecode"),
        ({"owner": "0x" + "33" * 20}, "owner"),
        ({"signer": "0x" + "44" * 20}, "signer"),
        ({"balance_wei": 0}, "balance"),
        ({"error": "rpc down"}, "chain_rpc"),
    ],
)
def test_preflight_fails_closed(change: dict, failed: str) -> None:
    effects = FakeIO()
    effects.chain = observation(**change)
    report = amoy.command_preflight(materials(), effects)
    assert report.passed is False
    assert failed in {check.name for check in report.checks if not check.ok}
    assert "create_database" not in effects.calls


def test_work_directory_inside_backend_temp_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(amoy.SafetyError):
        amoy.assert_isolated(amoy.BACKEND_ROOT / "temp" / "camera")
    amoy.assert_isolated(tmp_path)


def test_timeline_resolver_accepts_one_closed_segment(tmp_path: Path) -> None:
    filename = f"{CAMERA_ID}_20261203T120000Z.mp4"
    path = tmp_path / filename
    path.write_bytes(_minimal_mp4())
    amoy.write_closed_segment_timeline(
        tmp_path,
        filename,
        media_start=0.0,
        media_end=60.0,
    )
    assessment = amoy.assess_prepared_segment(
        path,
        camera_id=CAMERA_ID,
        file_start=0.0,
        file_duration=60.0,
    )
    assert assessment.ok is True
    assert assessment.reference_kind == "single_segment"
    assert assessment.started_at == STARTED
    assert assessment.ended_at == STARTED + timedelta(seconds=60)


def test_timeline_resolver_rejects_a_segment_without_the_closed_marker(
    tmp_path: Path,
) -> None:
    filename = f"{CAMERA_ID}_20261203T120000Z.mp4"
    path = tmp_path / filename
    path.write_bytes(_minimal_mp4())
    (tmp_path / "segments_run.csv").write_text(
        f"{filename},0.000000,60.000000\n",
        encoding="utf-8",
    )
    assessment = amoy.assess_prepared_segment(
        path,
        camera_id=CAMERA_ID,
        file_start=0.0,
        file_duration=60.0,
    )
    assert assessment.ok is False


def test_ffmpeg_command_is_one_minute_outside_the_repo(tmp_path: Path) -> None:
    destination = tmp_path / "segment.mp4"
    command = amoy.ffmpeg_testsrc_command(destination)
    assert command[command.index("-t") + 1] == "60"
    assert command[-1] == str(destination)
    assert "backend/temp" not in command[-1]


def test_run_publishes_once_and_compares_local_fingerprints(tmp_path: Path) -> None:
    effects = FakeIO()
    effects.create_database = _allow_create(effects)  # type: ignore[method-assign]
    report = amoy.command_run(materials(), effects, work_root=tmp_path)
    text = _emitted(report)
    assert report.passed is True
    assert effects.calls.count("publish") == 1
    assert effects.calls.count("verify") == 1
    assert effects.calls.count("fingerprint") == 2
    assert "create_database" in effects.calls
    assert report.public["tx"] == "0x" + "ab" * 32
    assert report.public["cid"] == "bafyteste2e"
    assert report.public["fingerprint_match"] == "true"
    assert "secret-db-pass" not in text
    assert AMOY_KEY not in text
    marker = (tmp_path / "publish-started.json").read_text(encoding="utf-8")
    assert AMOY_KEY not in marker


def test_run_does_not_retry_a_failed_publish(tmp_path: Path) -> None:
    effects = FakeIO()
    effects.create_database = _allow_create(effects)  # type: ignore[method-assign]
    effects.publish_result = amoy.PublishResult(False, "Processor returned false")
    report = amoy.command_run(materials(), effects, work_root=tmp_path)
    assert report.passed is False
    assert effects.calls.count("publish") == 1
    assert "verify" not in effects.calls
    assert "diagnose" in effects.calls
    assert (tmp_path / "publish-started.json").is_file()


def test_run_does_not_retry_when_publish_raises(tmp_path: Path) -> None:
    effects = FakeIO()
    effects.create_database = _allow_create(effects)  # type: ignore[method-assign]
    effects.publish_error = True
    report = amoy.command_run(materials(), effects, work_root=tmp_path)
    text = _emitted(report)
    assert report.passed is False
    assert effects.calls.count("publish") == 1
    assert AMOY_KEY not in text


def test_existing_marker_blocks_another_publish(tmp_path: Path) -> None:
    (tmp_path / "publish-started.json").write_text("{}", encoding="utf-8")
    effects = FakeIO()
    effects.create_database = _allow_create(effects)  # type: ignore[method-assign]
    report = amoy.command_run(materials(), effects, work_root=tmp_path)
    assert report.passed is False
    assert "publish" not in effects.calls
    assert "create_database" not in effects.calls
    assert "migrate" not in effects.calls


def test_existing_anchor_or_rows_block_publish(tmp_path: Path) -> None:
    effects = FakeIO()
    effects.create_database = _allow_create(effects)  # type: ignore[method-assign]
    effects.anchor = True
    report = amoy.command_run(materials(), effects, work_root=tmp_path)
    assert report.passed is False
    assert "publish" not in effects.calls
    assert not (tmp_path / "publish-started.json").exists()

    effects.calls.clear()
    effects.anchor = False
    effects.video_count = 1
    report = amoy.command_run(materials(), effects, work_root=tmp_path)
    assert report.passed is False
    assert "publish" not in effects.calls
    assert "generate_segment" not in effects.calls


def test_unsafe_work_directory_stops_before_create() -> None:
    effects = FakeIO()
    effects.create_database = _allow_create(effects)  # type: ignore[method-assign]
    report = amoy.command_run(
        materials(),
        effects,
        work_root=amoy.BACKEND_ROOT / "temp" / "amoy",
    )
    assert report.passed is False
    assert "create_database" not in effects.calls
    assert "publish" not in effects.calls


def test_local_fingerprint_change_fails_the_run(tmp_path: Path) -> None:
    effects = FakeIO()
    effects.create_database = _allow_create(effects)  # type: ignore[method-assign]
    effects.records_after = fingerprint(video_records=944)
    report = amoy.command_run(materials(), effects, work_root=tmp_path)
    assert report.passed is False
    assert report.public["fingerprint_match"] == "false"
    assert effects.calls.count("publish") == 1


def test_main_preflight_does_not_change_process_environment(tmp_path: Path) -> None:
    effects = FakeIO()
    snapshot = amoy.environment_snapshot(amoy.OVERRIDE_KEYS)
    code = amoy.main(
        ["preflight"],
        loader=lambda: materials(),
        io=effects,
        work_root=tmp_path,
        backend_env=tmp_path / "missing.env",
    )
    assert code == 0
    assert "create_database" not in effects.calls
    assert amoy.environment_snapshot(amoy.OVERRIDE_KEYS) == snapshot


def test_main_run_restores_the_environment(tmp_path: Path) -> None:
    backend = tmp_path / "backend.env"
    backend.write_text("PINATA_JWT=jwt-secret-value\n", encoding="utf-8")
    effects = FakeIO()
    effects.create_database = _allow_create(effects)  # type: ignore[method-assign]
    work = tmp_path / "work"
    work.mkdir()
    snapshot = amoy.environment_snapshot(amoy.OVERRIDE_KEYS)
    code = amoy.main(
        ["run"],
        loader=lambda: materials(),
        io=effects,
        work_root=work,
        backend_env=backend,
    )
    assert code == 0
    assert effects.calls.count("publish") == 1
    assert amoy.environment_snapshot(amoy.OVERRIDE_KEYS) == snapshot


def test_alembic_head_matches_the_repository() -> None:
    assert amoy.expected_alembic_head() == "20261118_000006"


def test_seed_inserts_one_camera_only_in_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BCRYPT_ROUNDS", "4")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine)
    session = factory()
    try:
        first = amoy.ensure_test_camera(session)
        second = amoy.ensure_test_camera(session)
        assert first == second
        assert session.query(User).count() == 1
        camera = session.query(Camera).one()
        assert camera.id == first
        assert camera.stream_url == amoy.TEST_STREAM_URL
        assert camera.deleted_at is None
    finally:
        session.close()
        engine.dispose()


def test_seed_refuses_the_local_database_url() -> None:
    with pytest.raises(amoy.SafetyError, match="datachain_amoy"):
        amoy.seed_amoy(materials().local_database_url)


def _assert_secret(actual: str, expected: str, label: str) -> None:
    if actual != expected:
        raise AssertionError(f"{label} override mismatch")


def _allow_create(effects: FakeIO):
    def create(_materials: object) -> None:
        effects.calls.append("create_database")

    return create
