#!/usr/bin/env python3
"""
Small one-way folder sync tool for copying test data from a fast local disk to a
slower network drive.

The default comparison uses file size and modified time. Use --checksum when you
need stricter comparison and can accept the extra read cost.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable


DEFAULT_EXCLUDES = [
    ".git",
    ".git/**",
    "__pycache__",
    "__pycache__/**",
    "*.pyc",
    ".pytest_cache",
    ".pytest_cache/**",
]

LogFn = Callable[[str], None]
ProgressFn = Callable[["SyncProgress"], None]


@dataclass(frozen=True)
class SyncConfig:
    source: Path
    destination: Path
    delete: bool
    dry_run: bool
    checksum: bool
    excludes: tuple[str, ...]
    retries: int
    retry_delay: float
    interval: float | None
    stable_seconds: float = 0.0


@dataclass
class SyncStats:
    copied: int = 0
    skipped: int = 0
    deleted: int = 0
    failed: int = 0
    bytes_copied: int = 0


@dataclass(frozen=True)
class SyncProgress:
    phase: str
    current: int = 0
    total: int = 0
    relative_path: str = ""
    bytes_copied: int = 0


def log(message: str) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] {message}", flush=True)


def normalize_relative(path: Path) -> str:
    return path.as_posix()


def is_excluded(relative_path: Path, patterns: Iterable[str]) -> bool:
    rel = normalize_relative(relative_path)
    name = relative_path.name

    for pattern in patterns:
        normalized = pattern.replace("\\", "/").strip()
        if not normalized:
            continue
        if fnmatch.fnmatch(rel, normalized) or fnmatch.fnmatch(name, normalized):
            return True
    return False


def file_hash(path: Path, block_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while True:
            chunk = file.read(block_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def files_match(source: Path, destination: Path, use_checksum: bool) -> bool:
    if not destination.exists() or not destination.is_file():
        return False

    source_stat = source.stat()
    destination_stat = destination.stat()

    if source_stat.st_size != destination_stat.st_size:
        return False

    if use_checksum:
        return file_hash(source) == file_hash(destination)

    # Windows and network filesystems can round timestamps differently. A small
    # tolerance avoids unnecessary copies when only timestamp precision differs.
    return abs(source_stat.st_mtime - destination_stat.st_mtime) <= 2


def is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def validate_sync_roots(source: Path, destination: Path) -> None:
    source_root = source.resolve()
    destination_root = destination.resolve()

    if source_root == destination_root:
        raise ValueError("Source and destination must be different folders.")
    if is_relative_to(source_root, destination_root):
        raise ValueError("Source must not be inside destination.")
    if is_relative_to(destination_root, source_root):
        raise ValueError("Destination must not be inside source.")


def wait_for_stable_file(path: Path, stable_seconds: float) -> None:
    if stable_seconds <= 0:
        return

    first = path.stat()
    time.sleep(stable_seconds)
    second = path.stat()
    if first.st_size != second.st_size or first.st_mtime != second.st_mtime:
        raise OSError(f"File is still changing: {path}")


def walk_source_files(source_root: Path, excludes: Iterable[str]) -> Iterable[tuple[Path, Path]]:
    for current_root, dir_names, file_names in os.walk(source_root):
        current = Path(current_root)
        relative_dir = current.relative_to(source_root)

        kept_dirs = []
        for dir_name in dir_names:
            relative = relative_dir / dir_name
            if not is_excluded(relative, excludes):
                kept_dirs.append(dir_name)
        dir_names[:] = kept_dirs

        for file_name in file_names:
            source_file = current / file_name
            relative_file = source_file.relative_to(source_root)
            if not is_excluded(relative_file, excludes):
                yield source_file, relative_file


def walk_destination_entries(destination_root: Path, excludes: Iterable[str]) -> Iterable[tuple[Path, Path]]:
    if not destination_root.exists():
        return

    for current_root, dir_names, file_names in os.walk(destination_root, topdown=False):
        current = Path(current_root)
        relative_dir = current.relative_to(destination_root)

        for file_name in file_names:
            destination_file = current / file_name
            relative_file = destination_file.relative_to(destination_root)
            if not is_excluded(relative_file, excludes):
                yield destination_file, relative_file

        for dir_name in dir_names:
            destination_dir = current / dir_name
            relative = relative_dir / dir_name
            if not is_excluded(relative, excludes):
                yield destination_dir, relative


def retry(operation, retries: int, retry_delay: float, logger: LogFn = log) -> None:
    last_error: Exception | None = None
    for attempt in range(1, retries + 2):
        try:
            operation()
            return
        except OSError as error:
            last_error = error
            if attempt > retries:
                break
            logger(f"Retry {attempt}/{retries} after error: {error}")
            time.sleep(retry_delay)

    assert last_error is not None
    raise last_error


def copy_file(source: Path, destination: Path, config: SyncConfig, logger: LogFn = log) -> int:
    size = source.stat().st_size

    if config.dry_run:
        logger(f"DRY-RUN copy: {source} -> {destination}")
        return size

    def operation() -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{destination.name}.",
            suffix=".tmp",
            dir=str(destination.parent),
        )
        os.close(fd)
        temp_path = Path(temp_name)
        try:
            shutil.copy2(source, temp_path)
            os.replace(temp_path, destination)
        finally:
            if temp_path.exists():
                temp_path.unlink()

    retry(operation, config.retries, config.retry_delay, logger)
    logger(f"Copied: {source} -> {destination}")
    return size


def delete_entry(path: Path, config: SyncConfig, logger: LogFn = log) -> None:
    if config.dry_run:
        logger(f"DRY-RUN delete: {path}")
        return

    def operation() -> None:
        if path.is_dir():
            path.rmdir()
        else:
            path.unlink()

    retry(operation, config.retries, config.retry_delay, logger)
    logger(f"Deleted: {path}")


def emit_progress(progress_callback: ProgressFn | None, progress: SyncProgress) -> None:
    if progress_callback is not None:
        progress_callback(progress)


def sync_once(
    config: SyncConfig,
    logger: LogFn = log,
    progress_callback: ProgressFn | None = None,
) -> SyncStats:
    stats = SyncStats()
    source_root = config.source.resolve()
    destination_root = config.destination.resolve()

    if not source_root.exists() or not source_root.is_dir():
        raise ValueError(f"Source does not exist or is not a directory: {source_root}")
    validate_sync_roots(source_root, destination_root)

    if not config.dry_run:
        destination_root.mkdir(parents=True, exist_ok=True)

    emit_progress(progress_callback, SyncProgress(phase="scanning"))
    source_files = list(walk_source_files(source_root, config.excludes))
    total_files = len(source_files)
    seen_relative_files: set[Path] = set()

    for index, (source_file, relative_file) in enumerate(source_files, start=1):
        destination_file = destination_root / relative_file
        seen_relative_files.add(relative_file)
        emit_progress(
            progress_callback,
            SyncProgress(
                phase="copying",
                current=index,
                total=total_files,
                relative_path=normalize_relative(relative_file),
                bytes_copied=stats.bytes_copied,
            ),
        )

        try:
            if files_match(source_file, destination_file, config.checksum):
                stats.skipped += 1
                continue

            wait_for_stable_file(source_file, config.stable_seconds)
            stats.bytes_copied += copy_file(source_file, destination_file, config, logger)
            stats.copied += 1
        except OSError as error:
            stats.failed += 1
            logger(f"FAILED copy {source_file} -> {destination_file}: {error}")

    if config.delete:
        emit_progress(progress_callback, SyncProgress(phase="deleting", total=total_files))
        for destination_entry, relative_entry in walk_destination_entries(destination_root, config.excludes):
            if relative_entry in seen_relative_files:
                continue
            try:
                delete_entry(destination_entry, config, logger)
                stats.deleted += 1
            except OSError as error:
                stats.failed += 1
                logger(f"FAILED delete {destination_entry}: {error}")

    emit_progress(
        progress_callback,
        SyncProgress(
            phase="done",
            current=total_files,
            total=total_files,
            bytes_copied=stats.bytes_copied,
        ),
    )
    return stats


def human_size(byte_count: int) -> str:
    value = float(byte_count)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{byte_count} B"


def load_config_file(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="One-way incremental folder sync from local disk to a network drive.",
    )
    parser.add_argument("--config", type=Path, help="Optional JSON config file.")
    parser.add_argument("--source", type=Path, help="Source folder on the remote machine.")
    parser.add_argument("--destination", type=Path, help="Destination folder on the network drive.")
    parser.add_argument("--delete", action="store_true", help="Delete destination files missing from source.")
    parser.add_argument("--dry-run", action="store_true", help="Show actions without changing files.")
    parser.add_argument("--checksum", action="store_true", help="Compare file contents with SHA-256.")
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Exclude glob pattern. Can be used multiple times. Example: --exclude output/*.log",
    )
    parser.add_argument("--no-default-excludes", action="store_true", help="Disable built-in excludes.")
    parser.add_argument("--retries", type=int, default=3, help="Retry count for network file operations.")
    parser.add_argument("--retry-delay", type=float, default=2.0, help="Seconds between retries.")
    parser.add_argument(
        "--stable-seconds",
        type=float,
        default=0.0,
        help="Wait N seconds and skip files that are still changing.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        help="Run continuously every N seconds. Omit this to sync once and exit.",
    )
    return parser.parse_args()


def build_config(args: argparse.Namespace) -> SyncConfig:
    file_config = load_config_file(args.config) if args.config else {}

    source = args.source or (Path(file_config["source"]) if "source" in file_config else None)
    destination = args.destination or (
        Path(file_config["destination"]) if "destination" in file_config else None
    )

    if source is None or destination is None:
        raise ValueError("Both --source and --destination are required, unless provided by --config.")

    config_excludes = tuple(file_config.get("exclude", []))
    default_excludes = () if args.no_default_excludes else tuple(DEFAULT_EXCLUDES)
    cli_excludes = tuple(args.exclude)

    return SyncConfig(
        source=source,
        destination=destination,
        delete=bool(args.delete or file_config.get("delete", False)),
        dry_run=bool(args.dry_run or file_config.get("dry_run", False)),
        checksum=bool(args.checksum or file_config.get("checksum", False)),
        excludes=default_excludes + config_excludes + cli_excludes,
        retries=int(file_config.get("retries", args.retries)),
        retry_delay=float(file_config.get("retry_delay", args.retry_delay)),
        interval=args.interval if args.interval is not None else file_config.get("interval"),
        stable_seconds=float(file_config.get("stable_seconds", args.stable_seconds)),
    )


def main() -> int:
    try:
        config = build_config(parse_args())
    except (OSError, ValueError, json.JSONDecodeError, KeyError) as error:
        print(f"Config error: {error}", file=sys.stderr)
        return 2

    log(f"Source: {config.source}")
    log(f"Destination: {config.destination}")
    log(f"Mode: {'dry-run' if config.dry_run else 'sync'}")

    while True:
        started = time.monotonic()
        try:
            stats = sync_once(config)
            elapsed = time.monotonic() - started
            log(
                "Done: "
                f"copied={stats.copied}, skipped={stats.skipped}, "
                f"deleted={stats.deleted}, failed={stats.failed}, "
                f"bytes={human_size(stats.bytes_copied)}, elapsed={elapsed:.1f}s"
            )
        except KeyboardInterrupt:
            log("Stopped by user.")
            return 130
        except Exception as error:
            log(f"FAILED sync: {error}")
            if config.interval is None:
                return 1

        if config.interval is None:
            return 0 if stats.failed == 0 else 1

        try:
            time.sleep(float(config.interval))
        except KeyboardInterrupt:
            log("Stopped by user.")
            return 130


if __name__ == "__main__":
    raise SystemExit(main())
