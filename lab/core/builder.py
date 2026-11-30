"""Turn approved review-queue items into a demo-app edit.

CursorCliBuilder writes one brief, runs the Cursor CLI in print mode with
``--force``, and keeps the edit only when two checks pass:

- ``git`` shows no path outside ``lab/packs/<pack>/``
- ``lab.core.snapshot`` can render the demo app for 3 brands

Any failure restores the pack directory from the copy taken before the CLI
ran. If the CLI is missing or ``CURSOR_API_KEY`` is unset, nothing is edited
and the brief is left at ``lab/review/build_brief.md`` to paste into Cursor.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

LAB_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = LAB_ROOT.parent
BRIEF_PATH = LAB_ROOT / "review" / "build_brief.md"

SmokeFn = Callable[[Path, list[Path]], tuple[bool, str]]


@dataclass
class BuildResult:
    ok: bool
    message: str
    brief_path: Path | None = None
    ran_cli: bool = False
    reverted: bool = False
    rejected_paths: list[str] = field(default_factory=list)
    smoked_brands: list[str] = field(default_factory=list)


class CursorCloudBuilder:
    """Stub for the Cursor Cloud Agents API. The Changes page uses the CLI."""

    def build(self, items: list[dict[str, Any]] | None = None) -> BuildResult:
        raise NotImplementedError(
            "CursorCloudBuilder is a stub. Use CursorCliBuilder for headless builds."
        )


def resolve_cursor_cli() -> str | None:
    """Path to the Cursor CLI binary, if one is on PATH."""
    for name in ("agent", "cursor-agent"):
        found = shutil.which(name)
        if found:
            return found
    return None


def render_brief(items: list[dict[str, Any]], *, pack: str) -> str:
    """One brief covering every approved item — concrete asks, not category labels."""
    lines = [
        f"# Build brief — lab/packs/{pack}/",
        "",
        f"Edit only files under `lab/packs/{pack}/`.",
        "Do not change files outside that folder.",
        "These are presentation changes a host already approved.",
        "For each item, implement the concrete ask and the described change "
        "(which tab, what moves, which of the brand's numbers it shows).",
        "",
    ]
    if not items:
        lines.append("No approved changes.")
        lines.append("")
    for item in items:
        ask = (item.get("ask") or item.get("summary") or item.get("id") or "change").strip()
        count = item.get("brand_count", 0)
        title = " ".join(ask.split())
        if len(title) > 120:
            title = title[:119] + "…"
        lines.append(f"## {title}")
        lines.append("")
        lines.append(f"Brands asking: {count} ({', '.join(item.get('brand_ids') or []) or '—'})")
        lines.append("")
        wrote = False
        for desc in item.get("descriptions") or []:
            if isinstance(desc, dict):
                change = desc.get("change") or "change"
                sentence = desc.get("sentence") or ""
                ask_bit = (desc.get("ask") or "").strip()
                if sentence:
                    who = desc.get("brand_id") or ""
                    prefix = f"{who}: " if who else ""
                    lines.append(f"- Ask → change ({change}): {prefix}{sentence}")
                    if ask_bit and ask_bit != sentence:
                        flat = " ".join(ask_bit.split())
                        if len(flat) > 300:
                            flat = flat[:299] + "…"
                        lines.append(f"  Brand ask: {flat}")
                    wrote = True
            elif desc:
                lines.append(f"- {desc}")
                wrote = True
        for quote in item.get("quotes") or []:
            if not isinstance(quote, dict):
                continue
            if not wrote:
                for desc in quote.get("descriptions") or []:
                    if not isinstance(desc, dict):
                        continue
                    sentence = desc.get("sentence") or ""
                    if not sentence:
                        continue
                    change = desc.get("change") or "change"
                    brand = quote.get("brand_id") or ""
                    lines.append(f"- Ask → change ({change}): {brand}: {sentence}".rstrip())
                    wrote = True
                described = (quote.get("described_change") or "").strip()
                if described and not quote.get("descriptions"):
                    brand = quote.get("brand_id") or ""
                    lines.append(f"- Described change ({brand}): {described}")
                    wrote = True
            text = (quote.get("ask") or quote.get("quote") or "").strip()
            if text:
                brand = quote.get("brand_id") or "brand"
                flat = " ".join(text.split())
                if len(flat) > 400:
                    flat = flat[:399] + "…"
                lines.append(f"> {brand} ask: {flat}")
                score = quote.get("change_round_score")
                if score is not None:
                    lines.append(f"> change-round score: {score}")
        if not wrote:
            lines.append("- (no concrete description on this item)")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def default_brand_dirs(repo_root: Path | None = None, *, limit: int = 3) -> list[Path]:
    """Up to ``limit`` brand data folders the demo app can open."""
    root = Path(repo_root) if repo_root is not None else REPO_ROOT
    found: list[Path] = []

    def take(path: Path) -> None:
        if len(found) >= limit:
            return
        if path.is_dir() and path not in found:
            found.append(path)

    library = root / "lab" / "library" / "brands" / "data"
    if library.is_dir():
        for brand in sorted(p for p in library.iterdir() if p.is_dir()):
            for child in sorted(p.iterdir()):
                if child.is_dir() and (child / "DATASET_MANIFEST.json").is_file():
                    take(child)
                    break
            if len(found) >= limit:
                return found
    brands = root / "brands"
    if brands.is_dir():
        for brand in sorted(p for p in brands.iterdir() if p.is_dir()):
            data = brand / "data"
            if data.is_dir() and (data / "DATASET_MANIFEST.json").is_file():
                take(data)
            if len(found) >= limit:
                break
    return found


def smoke_demo_app(app_path: Path, brand_dirs: list[Path]) -> tuple[bool, str]:
    """Render the demo app with snapshot.py. Needs 3 brand folders."""
    from lab.core.snapshot import capture_brand_snapshot

    app_path = Path(app_path)
    dirs = [Path(d) for d in brand_dirs[:3]]
    if len(dirs) < 3:
        return False, (
            f"Smoke test needs 3 brand data folders; found {len(dirs)}."
        )
    problems: list[str] = []
    for brand_dir in dirs:
        try:
            text, _tokens = capture_brand_snapshot(app_path, brand_dir)
        except Exception as exc:  # noqa: BLE001 — smoke failure must restore the app
            problems.append(f"{brand_dir.name}: {exc}")
            continue
        for line in text.splitlines():
            if line.startswith("errors:"):
                problems.append(f"{brand_dir.name}: {line}")
                break
    if problems:
        return False, "Smoke test failed: " + "; ".join(problems)
    names = ", ".join(d.name for d in dirs)
    return True, f"Smoke test passed on 3 brands ({names})."


def _inside_pack(rel: str, pack: str) -> bool:
    norm = rel.replace("\\", "/").lstrip("./")
    prefix = f"lab/packs/{pack}/"
    return norm.startswith(prefix)


def _git_paths(repo: Path) -> set[str]:
    if not (repo / ".git").exists():
        return set()
    names: list[str] = []
    commands = (
        ["git", "diff", "--name-only", "HEAD"],
        ["git", "diff", "--name-only", "--cached"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    )
    for args in commands:
        proc = subprocess.run(
            args,
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            continue
        names.extend(proc.stdout.splitlines())
    out: set[str] = set()
    for name in names:
        norm = name.strip().replace("\\", "/")
        if norm:
            out.add(norm)
    return out


def _hash_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _pack_hashes(repo: Path, pack_dir: Path) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    if not pack_dir.is_dir():
        return out
    for path in pack_dir.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(repo).as_posix()
        out[rel] = _hash_file(path)
    return out


def _read_bytes(path: Path) -> bytes | None:
    if path.is_file():
        return path.read_bytes()
    return None


class CursorCliBuilder:
    """Headless Cursor CLI build limited to one problem pack."""

    def __init__(
        self,
        *,
        pack: str = "fill_rate",
        repo_root: Path | None = None,
        cli_command: list[str] | None = None,
        environ: dict[str, str] | None = None,
        brief_path: Path | None = None,
        smoke: SmokeFn | None = None,
        brand_dirs: list[Path] | None = None,
        timeout_s: int = 900,
    ):
        self.pack = pack
        self.repo_root = Path(repo_root) if repo_root is not None else REPO_ROOT
        self.cli_command = cli_command
        self.environ = environ
        self.brief_path = Path(brief_path) if brief_path is not None else BRIEF_PATH
        self.smoke = smoke or smoke_demo_app
        self.brand_dirs = brand_dirs
        self.timeout_s = timeout_s

    def _env_map(self) -> dict[str, str]:
        if self.environ is not None:
            return dict(self.environ)
        return dict(os.environ)

    def _api_key(self) -> str:
        return (self._env_map().get("CURSOR_API_KEY") or "").strip()

    def _cli(self) -> list[str] | None:
        if self.cli_command:
            return list(self.cli_command)
        found = resolve_cursor_cli()
        if not found:
            return None
        return [found]

    def _brand_dirs(self) -> list[Path]:
        if self.brand_dirs is not None:
            return list(self.brand_dirs)
        return default_brand_dirs(self.repo_root, limit=3)

    def _write_brief(self, items: list[dict[str, Any]]) -> Path:
        text = render_brief(items, pack=self.pack)
        self.brief_path.parent.mkdir(parents=True, exist_ok=True)
        self.brief_path.write_text(text, encoding="utf-8")
        return self.brief_path

    def _hand_message(self, reason: str) -> str:
        location = self.brief_path
        try:
            location = self.brief_path.relative_to(self.repo_root)
        except ValueError:
            pass
        return (
            f"{reason} Nothing was edited. "
            f"The brief is at {location} — paste it into Cursor by hand."
        )

    def build(self, items: list[dict[str, Any]] | None = None) -> BuildResult:
        approved = list(items or [])
        if not approved:
            return BuildResult(ok=False, message="No approved changes to build.")
        brief = self._write_brief(approved)
        key = self._api_key()
        cli = self._cli()
        if cli is None:
            return BuildResult(
                ok=False,
                message=self._hand_message(
                    "Cursor CLI is not installed (looked for `agent` and `cursor-agent` on PATH)."
                ),
                brief_path=brief,
            )
        if not key:
            return BuildResult(
                ok=False,
                message=self._hand_message("CURSOR_API_KEY is not set."),
                brief_path=brief,
            )

        pack_dir = self.repo_root / "lab" / "packs" / self.pack
        if not pack_dir.is_dir():
            return BuildResult(
                ok=False,
                message=f"Pack folder not found: lab/packs/{self.pack}/",
                brief_path=brief,
            )

        backup_root = Path(tempfile.mkdtemp(prefix="fybud-pack-"))
        backup = backup_root / self.pack
        shutil.copytree(
            pack_dir,
            backup,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        before_git = _git_paths(self.repo_root)
        before_hash = _pack_hashes(self.repo_root, pack_dir)
        before_bytes: dict[str, bytes | None] = {}
        for rel in before_git:
            before_hash.setdefault(rel, _hash_file(self.repo_root / rel))
            before_bytes[rel] = _read_bytes(self.repo_root / rel)

        prompt = (
            f"Implement the approved changes in this brief. "
            f"Edit only files under lab/packs/{self.pack}/. "
            f"Do not modify any other path.\n\n"
            + brief.read_text(encoding="utf-8")
        )
        env = self._env_map()
        env["CURSOR_API_KEY"] = key
        try:
            proc = subprocess.run(
                [*cli, "--print", "--force", prompt],
                cwd=self.repo_root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=self.timeout_s,
            )
        except subprocess.TimeoutExpired:
            self._restore_pack(pack_dir, backup)
            shutil.rmtree(backup_root, ignore_errors=True)
            return BuildResult(
                ok=False,
                message="Cursor CLI timed out. The previous app version was kept.",
                brief_path=brief,
                ran_cli=True,
                reverted=True,
            )
        except OSError as exc:
            self._restore_pack(pack_dir, backup)
            shutil.rmtree(backup_root, ignore_errors=True)
            return BuildResult(
                ok=False,
                message=self._hand_message(f"Cursor CLI could not be started ({exc})."),
                brief_path=brief,
                ran_cli=False,
                reverted=True,
            )

        touched = self._touched_paths(before_git, before_hash)
        outside = [rel for rel in touched if not _inside_pack(rel, self.pack)]
        if proc.returncode != 0 or outside:
            self._restore_outside(outside, before_bytes)
            self._restore_pack(pack_dir, backup)
            shutil.rmtree(backup_root, ignore_errors=True)
            if outside:
                listed = ", ".join(outside)
                return BuildResult(
                    ok=False,
                    message=(
                        "Build rejected: git diff touches paths outside "
                        f"lab/packs/{self.pack}/ ({listed}). "
                        "The previous app version was kept."
                    ),
                    brief_path=brief,
                    ran_cli=True,
                    reverted=True,
                    rejected_paths=outside,
                )
            detail = (proc.stderr or proc.stdout or "").strip()
            if key and detail:
                detail = detail.replace(key, "***")
            if len(detail) > 500:
                detail = detail[:500] + "…"
            extra = f" {detail}" if detail else ""
            return BuildResult(
                ok=False,
                message=(
                    f"Cursor CLI exited {proc.returncode}.{extra} "
                    "The previous app version was kept."
                ),
                brief_path=brief,
                ran_cli=True,
                reverted=True,
            )

        app_path = pack_dir / "default_app.py"
        brands = self._brand_dirs()
        ok, smoke_message = self.smoke(app_path, brands)
        if not ok:
            self._restore_pack(pack_dir, backup)
            shutil.rmtree(backup_root, ignore_errors=True)
            return BuildResult(
                ok=False,
                message=f"{smoke_message} The previous app version was kept.",
                brief_path=brief,
                ran_cli=True,
                reverted=True,
                smoked_brands=[p.name for p in brands[:3]],
            )

        shutil.rmtree(backup_root, ignore_errors=True)
        return BuildResult(
            ok=True,
            message=f"Build applied under lab/packs/{self.pack}/. {smoke_message}",
            brief_path=brief,
            ran_cli=True,
            smoked_brands=[p.name for p in brands[:3]],
        )

    def _touched_paths(
        self,
        before_git: set[str],
        before_hash: dict[str, str | None],
    ) -> list[str]:
        after_git = _git_paths(self.repo_root)
        pack_dir = self.repo_root / "lab" / "packs" / self.pack
        candidates = set(before_hash) | before_git | after_git | set(_pack_hashes(self.repo_root, pack_dir))
        touched: list[str] = []
        for rel in sorted(candidates):
            now = _hash_file(self.repo_root / rel)
            if rel in before_hash:
                if now != before_hash[rel]:
                    touched.append(rel)
                continue
            if rel in after_git and rel not in before_git:
                touched.append(rel)
        return touched

    def _restore_pack(self, pack_dir: Path, backup: Path) -> None:
        if pack_dir.exists():
            shutil.rmtree(pack_dir)
        shutil.copytree(backup, pack_dir)

    def _restore_outside(
        self,
        paths: list[str],
        before_bytes: dict[str, bytes | None],
    ) -> None:
        for rel in paths:
            if _inside_pack(rel, self.pack):
                continue
            dest = self.repo_root / rel
            if rel in before_bytes:
                data = before_bytes[rel]
                if data is None:
                    if dest.is_file():
                        dest.unlink()
                    elif dest.is_dir():
                        shutil.rmtree(dest)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                continue
            if dest.exists() or (self.repo_root / ".git").exists():
                if (self.repo_root / ".git").exists():
                    subprocess.run(
                        ["git", "checkout", "HEAD", "--", rel],
                        cwd=self.repo_root,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                if dest.is_file() and rel not in before_bytes:
                    # New untracked file the CLI created. checkout won't remove it.
                    proc = subprocess.run(
                        ["git", "ls-files", "--error-unmatch", "--", rel],
                        cwd=self.repo_root,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    if proc.returncode != 0 and dest.is_file():
                        dest.unlink()
