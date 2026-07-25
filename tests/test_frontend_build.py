from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows launcher test")
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "frontend-build.ps1"


def run_guard(project_root: Path, mode: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(SCRIPT),
            "-Mode",
            mode,
            "-ProjectRoot",
            str(project_root),
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def create_source_checkout(project_root: Path) -> Path:
    frontend = project_root / "frontend"
    (frontend / "src").mkdir(parents=True)
    (frontend / "src" / "main.tsx").write_text("export const version = 1\n", encoding="utf-8")
    (frontend / "index.html").write_text("<div id='root'></div>\n", encoding="utf-8")
    (frontend / "package.json").write_text(
        json.dumps({"name": "frontend-build-test", "scripts": {"build": "echo build"}}),
        encoding="utf-8",
    )
    (frontend / "package-lock.json").write_text("{}\n", encoding="utf-8")
    (frontend / "tsconfig.json").write_text("{}\n", encoding="utf-8")
    (frontend / "vite.config.ts").write_text("export default {}\n", encoding="utf-8")
    return frontend


def test_records_current_build_and_detects_stale_source(tmp_path: Path) -> None:
    frontend = create_source_checkout(tmp_path)
    (frontend / "dist").mkdir()
    (frontend / "dist" / "index.html").write_text("built\n", encoding="utf-8")

    recorded = run_guard(tmp_path, "Record")
    assert recorded.returncode == 0, recorded.stderr
    state = json.loads((frontend / "dist" / "build-state.json").read_text(encoding="utf-8-sig"))
    assert state["schema_version"] == 1
    assert len(state["source_fingerprint"]) == 64
    assert state["built_at_utc"]
    assert run_guard(tmp_path, "Check").returncode == 0

    (frontend / "src" / "main.tsx").write_text("export const version = 2\n", encoding="utf-8")
    stale = run_guard(tmp_path, "Check")
    assert stale.returncode == 2
    assert "missing or stale" in stale.stderr


def test_ensure_rebuilds_with_existing_local_toolchain(tmp_path: Path) -> None:
    if shutil.which("npm.cmd") is None:
        pytest.skip("npm.cmd is unavailable")
    frontend = create_source_checkout(tmp_path)
    tools = frontend / "node_modules" / ".bin"
    tools.mkdir(parents=True)
    (tools / "vite.cmd").write_text("@exit /b 0\n", encoding="utf-8")
    (tools / "tsc.cmd").write_text("@exit /b 0\n", encoding="utf-8")
    escaped_script = str(SCRIPT).replace("'", "''")
    (tmp_path / "fake-build.ps1").write_text(
        "New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot 'frontend\\dist') | Out-Null\n"
        "Set-Content -Encoding UTF8 -Path (Join-Path $PSScriptRoot 'frontend\\dist\\index.html') -Value 'built'\n"
        f"& '{escaped_script}' -Mode Record -ProjectRoot $PSScriptRoot\n"
        "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\n",
        encoding="utf-8",
    )
    (frontend / "package.json").write_text(
        json.dumps(
            {
                "name": "frontend-build-test",
                "scripts": {
                    "build": "powershell.exe -NoProfile -ExecutionPolicy Bypass -File ../fake-build.ps1"
                },
            }
        ),
        encoding="utf-8",
    )

    ensured = run_guard(tmp_path, "Ensure")
    assert ensured.returncode == 0, ensured.stdout + ensured.stderr
    first_state = json.loads(
        (frontend / "dist" / "build-state.json").read_text(encoding="utf-8-sig")
    )

    (frontend / "src" / "main.tsx").write_text("export const version = 3\n", encoding="utf-8")
    refreshed = run_guard(tmp_path, "Ensure")
    assert refreshed.returncode == 0, refreshed.stdout + refreshed.stderr
    second_state = json.loads(
        (frontend / "dist" / "build-state.json").read_text(encoding="utf-8-sig")
    )
    assert second_state["source_fingerprint"] != first_state["source_fingerprint"]
    assert run_guard(tmp_path, "Check").returncode == 0


def test_ensure_never_installs_missing_build_tools(tmp_path: Path) -> None:
    create_source_checkout(tmp_path)

    result = run_guard(tmp_path, "Ensure")

    assert result.returncode != 0
    output = result.stdout + result.stderr
    assert "No packages were installed automatically" in output
    assert "npm.cmd install" in output
    assert not (tmp_path / "frontend" / "node_modules").exists()


def test_packaged_frontend_starts_without_source_or_node(tmp_path: Path) -> None:
    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("packaged\n", encoding="utf-8")

    result = run_guard(tmp_path, "Ensure")

    assert result.returncode == 0, result.stderr
    assert "Using packaged frontend build" in result.stdout
