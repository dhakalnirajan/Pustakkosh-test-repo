import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROMOTER = ROOT / "scripts" / "promote_tenant_model_release.py"


def _make_release(tmp_path: Path, synthetic: bool) -> tuple[Path, str]:
    tenant = "tenant_" + "a" * 24
    release = tmp_path / "release"
    release.mkdir()
    for name, payload in {
        "item_ids.json": b"[]",
        "item_embeddings.npy": b"placeholder-npy-for-promotion-test",
        "popularity.json": b"{}",
    }.items():
        (release / name).write_bytes(payload)
    files = [
        {"path": name, "sha256": hashlib.sha256((release / name).read_bytes()).hexdigest()}
        for name in ["item_ids.json", "item_embeddings.npy", "popularity.json"]
    ]
    (release / "manifest.json").write_text(json.dumps({
        "release_id": "promotion-test",
        "tenant_pseudonym": tenant,
        "synthetic_interactions": synthetic,
        "files": files,
    }))
    return release, tenant


def test_synthetic_feedback_release_is_blocked_by_default(tmp_path):
    release, tenant = _make_release(tmp_path, synthetic=True)
    result = subprocess.run(
        [sys.executable, str(PROMOTER), "--release-dir", str(release),
         "--tenant-pseudonym", tenant, "--model-root", str(tmp_path / "models")],
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "synthetic interactions" in result.stderr


def test_synthetic_release_can_only_be_promoted_with_explicit_dev_override(tmp_path):
    release, tenant = _make_release(tmp_path, synthetic=True)
    result = subprocess.run(
        [sys.executable, str(PROMOTER), "--release-dir", str(release),
         "--tenant-pseudonym", tenant, "--model-root", str(tmp_path / "models"),
         "--allow-synthetic"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "models" / "tenants" / tenant / "current").is_symlink()
