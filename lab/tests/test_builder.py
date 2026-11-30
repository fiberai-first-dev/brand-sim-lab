"""CursorCliBuilder with a fake CLI: path guard, smoke test, brief fallback."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lab.core.builder import (  # noqa: E402
    CursorCliBuilder,
    CursorCloudBuilder,
    render_brief,
    smoke_demo_app,
)

FAKE_CLI = r"""
import os, pathlib, sys
root = pathlib.Path.cwd()
args = sys.argv[1:]
if "--print" not in args or "--force" not in args:
    sys.stderr.write("expected --print and --force\n")
    sys.exit(3)
if not os.environ.get("CURSOR_API_KEY"):
    sys.stderr.write("missing CURSOR_API_KEY\n")
    sys.exit(3)
mode = os.environ.get("FAKE_CLI_MODE", "inside")
app = root / "lab" / "packs" / "fill_rate" / "default_app.py"
if mode == "inside":
    app.write_text(app.read_text(encoding="utf-8") + "\n# built\n", encoding="utf-8")
elif mode == "outside":
    (root / "outside.txt").write_text("nope\n", encoding="utf-8")
    app.write_text(app.read_text(encoding="utf-8") + "\n# built\n", encoding="utf-8")
elif mode == "fail":
    app.write_text(app.read_text(encoding="utf-8") + "\n# built\n", encoding="utf-8")
    sys.exit(1)
"""

APPROVED = [
    {
        "id": "chg_test",
        "summary": "filters",
        "brand_count": 2,
        "status": "approve",
        "descriptions": [
            {
                "change": "filters",
                "sentence": "On the Monthly KPIs tab, the channel filter moves to the top and the table keeps showing Avg accepted fill %: 92.4.",
            }
        ],
        "quotes": [
            {
                "brand_id": "B01",
                "quote": "Please adjust filters.",
                "change_round_score": 4,
                "descriptions": [],
            }
        ],
    }
]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _repo(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    app = repo / "lab" / "packs" / "fill_rate" / "default_app.py"
    app.parent.mkdir(parents=True)
    app.write_text("version-one\n", encoding="utf-8")
    (repo / "README.md").write_text("root\n", encoding="utf-8")
    _git(repo, "init")
    _git(repo, "add", "-A")
    subprocess.run(
        [
            "git",
            "-c",
            "user.email=test@example.com",
            "-c",
            "user.name=test",
            "commit",
            "-m",
            "init",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE_CLI, encoding="utf-8")
    return repo, script


def _builder(repo: Path, script: Path, *, mode: str, smoke, key: str | None = "test-key"):
    env = dict(os_environ())
    env.pop("CURSOR_API_KEY", None)
    env["FAKE_CLI_MODE"] = mode
    if key:
        env["CURSOR_API_KEY"] = key
    brands = []
    for name in ("B01", "B02", "B03"):
        path = repo / "brands" / name
        path.mkdir(parents=True)
        brands.append(path)
    return CursorCliBuilder(
        pack="fill_rate",
        repo_root=repo,
        cli_command=[sys.executable, str(script)],
        environ=env,
        brief_path=repo / "lab" / "review" / "build_brief.md",
        smoke=smoke,
        brand_dirs=brands,
    )


def os_environ() -> dict[str, str]:
    import os

    return dict(os.environ)


def test_missing_key_writes_brief_and_does_not_edit(tmp_path):
    repo, script = _repo(tmp_path)
    app = repo / "lab" / "packs" / "fill_rate" / "default_app.py"
    before = app.read_text(encoding="utf-8")
    result = _builder(repo, script, mode="inside", smoke=lambda *_: (True, "ok"), key=None).build(
        APPROVED
    )
    assert result.ok is False
    assert result.ran_cli is False
    assert "CURSOR_API_KEY" in result.message
    assert "paste" in result.message.lower()
    assert result.brief_path is not None and result.brief_path.is_file()
    assert "92.4" in result.brief_path.read_text(encoding="utf-8")
    assert app.read_text(encoding="utf-8") == before


def test_missing_cli_writes_brief(tmp_path, monkeypatch):
    repo, _script = _repo(tmp_path)
    monkeypatch.setattr("lab.core.builder.resolve_cursor_cli", lambda: None)
    env = os_environ()
    env["CURSOR_API_KEY"] = "test-key"
    builder = CursorCliBuilder(
        pack="fill_rate",
        repo_root=repo,
        cli_command=None,
        environ=env,
        brief_path=repo / "lab" / "review" / "build_brief.md",
    )
    result = builder.build(APPROVED)
    assert result.ok is False
    assert "not installed" in result.message.lower()
    assert "paste" in result.message.lower()
    brief = result.brief_path.read_text(encoding="utf-8")
    assert "lab/packs/fill_rate/" in brief
    assert "92.4" in brief


def test_fake_cli_keeps_in_pack_edit_after_smoke(tmp_path):
    repo, script = _repo(tmp_path)
    seen: list[list[Path]] = []

    def smoke(app, brands):
        seen.append(list(brands))
        return True, "Smoke test passed on 3 brands."

    result = _builder(repo, script, mode="inside", smoke=smoke).build(APPROVED)
    app = repo / "lab" / "packs" / "fill_rate" / "default_app.py"
    assert result.ok is True
    assert result.ran_cli is True
    assert "# built" in app.read_text(encoding="utf-8")
    assert len(seen) == 1
    assert len(seen[0]) == 3


def test_fake_cli_outside_path_is_rejected_and_restored(tmp_path):
    repo, script = _repo(tmp_path)
    app = repo / "lab" / "packs" / "fill_rate" / "default_app.py"
    result = _builder(
        repo, script, mode="outside", smoke=lambda *_: (True, "should not keep")
    ).build(APPROVED)
    assert result.ok is False
    assert result.reverted is True
    assert any(path.endswith("outside.txt") for path in result.rejected_paths)
    assert not (repo / "outside.txt").exists()
    assert app.read_text(encoding="utf-8") == "version-one\n"


def test_smoke_failure_keeps_previous_app(tmp_path):
    repo, script = _repo(tmp_path)
    app = repo / "lab" / "packs" / "fill_rate" / "default_app.py"

    def smoke(_app, _brands):
        return False, "Smoke test failed: B01: errors: boom"

    result = _builder(repo, script, mode="inside", smoke=smoke).build(APPROVED)
    assert result.ok is False
    assert result.reverted is True
    assert "previous app version" in result.message.lower()
    assert app.read_text(encoding="utf-8") == "version-one\n"


def test_cli_failure_keeps_previous_app(tmp_path):
    repo, script = _repo(tmp_path)
    app = repo / "lab" / "packs" / "fill_rate" / "default_app.py"
    result = _builder(repo, script, mode="fail", smoke=lambda *_: (True, "ok")).build(APPROVED)
    assert result.ok is False
    assert result.reverted is True
    assert app.read_text(encoding="utf-8") == "version-one\n"


def test_cloud_builder_is_a_stub():
    try:
        CursorCloudBuilder().build([])
    except NotImplementedError as exc:
        assert "CursorCliBuilder" in str(exc)
    else:
        raise AssertionError("CursorCloudBuilder should stay a stub")


def test_smoke_demo_app_uses_snapshot_on_three_brands(tmp_path, monkeypatch):
    calls: list[Path] = []

    def fake(app, brand, **kwargs):
        calls.append(brand)
        return "LAYOUT\ntabs: Monthly KPIs\n", 12

    monkeypatch.setattr("lab.core.snapshot.capture_brand_snapshot", fake)
    app = tmp_path / "default_app.py"
    app.write_text("print('ok')\n", encoding="utf-8")
    dirs = []
    for name in ("B01", "B02", "B03"):
        path = tmp_path / name
        path.mkdir()
        dirs.append(path)
    ok, message = smoke_demo_app(app, dirs)
    assert ok is True
    assert calls == dirs
    assert "3 brands" in message


def test_smoke_demo_app_fails_when_snapshot_reports_errors(tmp_path, monkeypatch):
    def fake(app, brand, **kwargs):
        return "LAYOUT\ntabs: Monthly KPIs\nerrors: boom\n", 8

    monkeypatch.setattr("lab.core.snapshot.capture_brand_snapshot", fake)
    app = tmp_path / "default_app.py"
    app.write_text("x\n", encoding="utf-8")
    dirs = [tmp_path / name for name in ("B01", "B02", "B03")]
    for path in dirs:
        path.mkdir()
    ok, message = smoke_demo_app(app, dirs)
    assert ok is False
    assert "errors" in message


def test_render_brief_includes_concrete_description():
    text = render_brief(APPROVED, pack="fill_rate")
    assert "Monthly KPIs" in text
    assert "92.4" in text
    assert "lab/packs/fill_rate/" in text
