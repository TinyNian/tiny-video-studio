#!/usr/bin/env python3
"""video-studio 状态快照与回滚（只用标准库）。

在视频项目目录下执行：
  python3 ~/.agents/skills/video-studio/scripts/state_snapshot.py save --project . --label pre-refactor
  python3 ~/.agents/skills/video-studio/scripts/state_snapshot.py list --project .
  python3 ~/.agents/skills/video-studio/scripts/state_snapshot.py rollback --project . --snap pre-refactor [--dry-run]

进快照的文件：项目根目录下的 timeline.ir.json、SPEC.md 等默认状态文件，加上
`.video-studio/snapshot-files.txt` 里列的源码（每行一个相对路径或 glob，# 开头为注释），
再加上命令行的 --files、--glob。

手动快照由 save 留下，不会被自动删除，`--snap latest` 只指最近一个手动快照。
自动快照由 `validate_shots.py --snapshot` 校验通过时和 rollback 回滚前保护现场留下，只保留最近 30 个。
`--snap` 可写 latest、标签（同标签取最近一个）、完整 ID、序号或 ID 前缀。

退出码：0 成功；1 没有可快照的文件或写入出错；2 参数、项目目录或快照名有误。
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import pathlib
import re
import shutil
import sys
from typing import Any

SNAPSHOT_ROOT_REL = pathlib.Path(".video-studio") / "snapshots"
INCLUDE_CONFIG_REL = pathlib.Path(".video-studio") / "snapshot-files.txt"

DEFAULT_STATE_FILES = [
    "timeline.ir.json",
    "SPEC.md",
    "voice.md",
    "timing.json",
    "项目创作档案.md",
    "错题与经验集.md",
    "脚本定稿.md",
]
IGNORED_DIRS = {".git", ".video-studio", "node_modules", "__pycache__", ".next", ".cache", "dist", "build", "out", "qa_out", "render_out"}
BINARY_MEDIA_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".wav", ".mp3", ".flac", ".m4a", ".aac", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".zip", ".tar", ".gz"}
MAX_GLOB_FILE_BYTES = 5 * 1024 * 1024  # glob 命中的单个文件超过 5 MB 不进快照
AUTO_SOURCES = {"validate_shots", "rollback-guard"}
MAX_AUTO_KEEP = 30
SCRIPT_HINT = "python3 ~/.agents/skills/video-studio/scripts/state_snapshot.py"


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for buf in iter(lambda: f.read(1024 * 1024), b""):
            h.update(buf)
    return h.hexdigest()


def sanitize_label(label: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_\-一-鿿]+", "-", label.strip()).strip("-")
    return cleaned[:48] or "manual"


def _is_within(child: pathlib.Path, parent: pathlib.Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _has_ignored_dir(rel_path: pathlib.Path) -> bool:
    return any(part in IGNORED_DIRS for part in rel_path.parts[:-1])


def source_patterns(root: pathlib.Path, globs: list[str] | None = None) -> list[str]:
    """snapshot-files.txt 里的写法加上命令行 --glob，去重后按原顺序返回。"""
    patterns: list[str] = []
    cfg = root / INCLUDE_CONFIG_REL
    if cfg.is_file():
        for raw in cfg.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#"):
                patterns.append(line)
    patterns += list(globs or [])
    return list(dict.fromkeys(patterns))


def collect_target_files(
    root: pathlib.Path,
    extra_files: list[str] | None = None,
    globs: list[str] | None = None,
) -> tuple[list[pathlib.Path], int]:
    """返回 (待快照的相对路径列表, 其中由 glob 或 snapshot-files.txt 命中的文件数)。"""
    collected: dict[str, pathlib.Path] = {}

    def add_explicit(p: pathlib.Path) -> None:
        if p.is_file() and _is_within(p, root):
            rel = p.resolve().relative_to(root)
            if not _has_ignored_dir(rel):
                collected[rel.as_posix()] = rel

    for name in DEFAULT_STATE_FILES:
        add_explicit(root / name)
    for item in extra_files or []:
        cand = pathlib.Path(item)
        add_explicit(cand if cand.is_absolute() else root / cand)

    matched: set[str] = set()
    for pattern in source_patterns(root, globs):
        if pathlib.PurePath(pattern).is_absolute():
            raise ValueError(f"glob 要写成相对项目目录的路径：{pattern}")
        for match in root.glob(pattern):
            if not match.is_file() or not _is_within(match, root):
                continue
            rel = match.resolve().relative_to(root)
            if _has_ignored_dir(rel) or rel.suffix.lower() in BINARY_MEDIA_EXTS:
                continue
            try:
                if match.stat().st_size > MAX_GLOB_FILE_BYTES:
                    continue
            except OSError:
                continue
            collected[rel.as_posix()] = rel
            if rel.as_posix() not in DEFAULT_STATE_FILES:  # 只算源码，不算 timeline.ir.json 这类状态文件
                matched.add(rel.as_posix())
    return [collected[k] for k in sorted(collected)], len(matched)


def source_note(res: dict[str, Any]) -> str | None:
    """快照里没有源码时返回一句提示，否则返回 None。"""
    if res.get("pattern_files"):
        return None
    if res.get("patterns"):
        return "本次快照不含源码：snapshot-files.txt 或 --glob 里的写法没有匹配到源码文件。"
    return "本次快照不含源码：项目里没有 .video-studio/snapshot-files.txt，也没传 --glob。"


def is_auto(snap: dict[str, Any]) -> bool:
    return snap.get("source") in AUTO_SOURCES


def list_snapshots(project_root: pathlib.Path) -> list[dict[str, Any]]:
    """按创建顺序（序号）从旧到新返回快照 manifest。"""
    snap_root = project_root.resolve() / SNAPSHOT_ROOT_REL
    if not snap_root.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for entry in snap_root.iterdir():
        mf = entry / "manifest.json"
        if entry.is_dir() and mf.is_file():
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            data["_dir"] = str(entry)
            items.append(data)
    items.sort(key=lambda s: (s.get("seq", 0), s.get("created_at", ""), s.get("id", "")))
    return items


def resolve_snapshot(project_root: pathlib.Path, ref: str) -> tuple[pathlib.Path, dict[str, Any]]:
    snaps = list_snapshots(project_root)
    if not snaps:
        raise ValueError(f"项目里还没有任何快照：{project_root.resolve() / SNAPSHOT_ROOT_REL}")
    if ref == "latest":
        manual = [s for s in snaps if not is_auto(s)]
        if not manual:
            raise ValueError("还没有手动快照（latest 只指最近一个手动快照）。用 list 查看，再按标签或 ID 指定。")
        chosen = manual[-1]
    else:
        by_id = [s for s in snaps if s.get("id") == ref]
        by_label = [s for s in snaps if ref in (s.get("label"), sanitize_label(str(s.get("label", ""))))]
        by_seq = [s for s in snaps if ref.isdigit() and s.get("seq") == int(ref)]
        prefix = [s for s in snaps if str(s.get("id", "")).startswith(ref)]
        if by_id:
            chosen = by_id[0]
        elif by_label:
            chosen = by_label[-1]  # 同标签取最近一个
        elif by_seq:
            chosen = by_seq[-1]
        elif len(prefix) == 1:
            chosen = prefix[0]
        elif prefix:
            raise ValueError(f"`{ref}` 匹配到多个快照：{', '.join(s['id'] for s in prefix[:5])}")
        else:
            raise ValueError(f"找不到快照 `{ref}`，用 list 查看已有快照。")
    return pathlib.Path(chosen["_dir"]), chosen


def _prune_auto(root: pathlib.Path) -> list[str]:
    """只裁自动快照，保留最近 MAX_AUTO_KEEP 个；手动快照永远不动。"""
    autos = [s for s in list_snapshots(root) if is_auto(s)]
    pruned: list[str] = []
    for old in autos[: max(0, len(autos) - MAX_AUTO_KEEP)]:
        shutil.rmtree(old["_dir"], ignore_errors=True)
        pruned.append(old["id"])
    return pruned


def save_snapshot(
    project_root: pathlib.Path,
    label: str = "manual",
    extra_files: list[str] | None = None,
    globs: list[str] | None = None,
    source: str = "manual",
    prune: bool = True,
) -> dict[str, Any]:
    root = pathlib.Path(project_root).resolve()
    if not root.is_dir():
        raise ValueError(f"项目目录不存在：{root}")

    rel_files, pattern_files = collect_target_files(root, extra_files=extra_files, globs=globs)
    if extra_files:
        saved = {root / rel for rel in rel_files}
        skipped = [name for name in extra_files if (root / name).resolve() not in saved]
        if skipped:
            raise ValueError("指定文件未纳入快照，检查路径及项目范围：" + "、".join(map(str, skipped)))
    patterns = source_patterns(root, globs)
    if not rel_files:
        return {"status": "NO_FILES", "snapshot_id": None, "patterns": patterns, "pattern_files": 0}

    snap_root = root / SNAPSHOT_ROOT_REL
    snap_root.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now().astimezone()
    safe_label = sanitize_label(label)
    seq = max((s.get("seq", 0) for s in list_snapshots(root)), default=0) + 1
    while True:  # 用 mkdir 占位，序号冲突就加一
        snap_id = f"{seq:04d}_{now.strftime('%Y%m%d-%H%M%S')}_{safe_label}"
        snap_dir = snap_root / snap_id
        try:
            snap_dir.mkdir()
            break
        except FileExistsError:
            seq += 1

    files_meta: dict[str, dict[str, Any]] = {}
    try:
        for rel in rel_files:
            dst = snap_dir / "files" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / rel, dst)
            files_meta[rel.as_posix()] = {"sha256": sha256_file(dst), "size": dst.stat().st_size}
        manifest = {
            "schema_version": "video-studio.snapshot.v2",
            "id": snap_id,
            "seq": seq,
            "created_at": now.isoformat(timespec="seconds"),
            "label": label,
            "source": source,
            "project_root": str(root),
            "file_count": len(files_meta),
            "total_bytes": sum(m["size"] for m in files_meta.values()),
            "patterns": patterns,
            "files": files_meta,
        }
        (snap_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except BaseException:
        shutil.rmtree(snap_dir, ignore_errors=True)
        raise

    pruned = _prune_auto(root) if prune and source in AUTO_SOURCES else []
    return {
        "status": "SAVED",
        "snapshot_id": snap_id,
        "snapshot_dir": str(snap_dir),
        "seq": seq,
        "file_count": manifest["file_count"],
        "total_bytes": manifest["total_bytes"],
        "patterns": patterns,
        "pattern_files": pattern_files,
        "pruned_auto_snapshots": pruned,
    }


def rollback_snapshot(
    project_root: pathlib.Path,
    snap_ref: str,
    dry_run: bool = False,
) -> dict[str, Any]:
    root = pathlib.Path(project_root).resolve()
    snap_dir, mf = resolve_snapshot(root, snap_ref)
    snap_files: dict[str, dict[str, Any]] = mf.get("files", {})

    to_restore: list[str] = []
    unchanged: list[str] = []
    for rel_str, meta in sorted(snap_files.items()):
        dst = root / rel_str
        src = snap_dir / "files" / rel_str
        if not _is_within(src, snap_dir / "files") or not _is_within(dst, root):
            raise RuntimeError(f"文件不在快照或项目范围内：{rel_str}")
        if not src.is_file() or sha256_file(src) != meta.get("sha256"):
            raise RuntimeError(f"快照文件缺失或与保存时不符：{rel_str}。未执行回滚。")
        if dst.exists() and not dst.is_file():
            raise RuntimeError(f"回滚目标不是文件：{rel_str}")
        (unchanged if dst.is_file() and sha256_file(dst) == meta.get("sha256") else to_restore).append(rel_str)

    # 快照之后新增的文件：只列出来，不删
    now_files, _ = collect_target_files(root, globs=mf.get("patterns"))
    added_since = sorted({r.as_posix() for r in now_files} - set(snap_files))

    backup_id = None
    if not dry_run and to_restore:
        # 先把当前现场存一份自动快照；回滚过程中不裁剪快照
        existing = [rel for rel in snap_files if (root / rel).is_file()]
        backup = save_snapshot(root, label=f"pre-rollback-to-{mf.get('label', mf['id'])}", extra_files=existing, source="rollback-guard", prune=False)
        backup_id = backup.get("snapshot_id")
        for rel_str in to_restore:
            dst = root / rel_str
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap_dir / "files" / rel_str, dst)

    return {
        "status": "DRY_RUN" if dry_run else ("ROLLED_BACK" if to_restore else "NOOP"),
        "target_snapshot": mf["id"],
        "restored_files": to_restore,
        "unchanged_files": unchanged,
        "added_since_files": added_since,
        "pre_rollback_backup": backup_id,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="video-studio 状态快照与回滚（在视频项目目录下执行）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--project", type=pathlib.Path, default=pathlib.Path("."), help="视频项目根目录，默认当前目录")

    p_save = sub.add_parser("save", help="保存一个手动快照")
    add_common(p_save)
    p_save.add_argument("--label", default="manual", help="快照标签，如 pre-refactor；回滚时可以直接按标签找")
    p_save.add_argument("--files", nargs="*", default=[], help="额外纳入快照的文件")
    p_save.add_argument("--glob", action="append", default=[], help="额外纳入快照的相对路径 glob，可重复")

    p_list = sub.add_parser("list", help="列出快照，最新的在前")
    add_common(p_list)

    p_rb = sub.add_parser("rollback", help="回滚到指定快照")
    add_common(p_rb)
    p_rb.add_argument("--snap", default="latest", help="latest（最近一个手动快照）、标签、ID 或序号，默认 latest")
    p_rb.add_argument("--dry-run", action="store_true", help="只预览，不写文件")

    args = ap.parse_args()
    try:
        if args.cmd == "save":
            res = save_snapshot(args.project, label=args.label, extra_files=args.files, globs=args.glob, source="cli")
            if res["status"] == "NO_FILES":
                print("[NO_FILES] 没找到可快照的文件：项目里没有 timeline.ir.json、SPEC.md 等默认状态文件。", file=sys.stderr)
                print("  在视频项目目录新建 .video-studio/snapshot-files.txt，每行写一个相对路径或 glob（如 src/**/*.tsx），", file=sys.stderr)
                print("  或用 --files、--glob 临时指定。", file=sys.stderr)
                return 1
            print(f"[SAVED] {res['snapshot_id']} | 文件 {res['file_count']} ({res['total_bytes']} B)")
            if note := source_note(res):
                print(f"  {note}")
            print(f"  回滚：{SCRIPT_HINT} rollback --project {args.project} --snap {sanitize_label(args.label)}")
            return 0

        if args.cmd == "list":
            if not args.project.is_dir():
                raise ValueError(f"项目目录不存在：{args.project}")
            snaps = list_snapshots(args.project)
            latest = next((s["id"] for s in reversed(snaps) if not is_auto(s)), None)
            for s in reversed(snaps):
                kind = f"自动:{s.get('source')}" if is_auto(s) else "手动"
                mark = "  <- latest" if s["id"] == latest else ""
                print(f"{s['id']}  |  {s['created_at']}  |  {kind}  |  标签 {s.get('label')}  |  文件 {s['file_count']}{mark}")
            if not snaps:
                print("还没有快照。")
            return 0

        res = rollback_snapshot(args.project, args.snap, dry_run=args.dry_run)
        print(f"[{res['status']}] 目标快照：{res['target_snapshot']}")
        if res["pre_rollback_backup"]:
            print(f"  已保护回滚前的现场：{res['pre_rollback_backup']}")
        if res["restored_files"]:
            print(f"  {'将恢复' if args.dry_run else '已恢复'} {len(res['restored_files'])} 个文件：{', '.join(res['restored_files'])}")
        print(f"  与快照一致、无需恢复：{len(res['unchanged_files'])} 个")
        if res["added_since_files"]:
            print(f"  快照之后新增、未删除的文件（{len(res['added_since_files'])}）：{', '.join(res['added_since_files'])}")
            print("  脚本不会删文件，不需要的请手动处理。")
        return 0
    except ValueError as exc:  # 项目目录、快照名、glob 写法有误
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
