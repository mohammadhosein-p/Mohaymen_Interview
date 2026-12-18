#!/usr/bin/env python3
"""
Automated Log Archive Manager (Steps 6 & 12)
Safely validates, compresses (.gz), verifies (SHA-256), records metadata,
and archives processed JSON log files without touching original incoming files.
Zero external dependencies (Python standard library only).
"""

import argparse
import base64
import gzip
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def es_request(es_url: str, path: str, user: str, password: str, payload: dict = None) -> dict:
    """Send an authenticated JSON request to Elasticsearch (bypassing system proxies)."""
    url = f"{es_url.rstrip('/')}/{path.lstrip('/')}"
    token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    headers = {"Authorization": f"Basic {token}"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_es_health(es_url: str, user: str, password: str) -> str:
    """Ensure Elasticsearch cluster is reachable and not red."""
    health = es_request(es_url, "/_cluster/health", user, password)
    status = health.get("status", "unknown")
    if status not in ("green", "yellow"):
        raise RuntimeError(f"Elasticsearch cluster status is '{status}' (refusing to archive).")
    return status


def count_json_records(file_path: Path) -> int:
    """Count multi-line concatenated JSON objects in a UTF-8 (with optional BOM) file."""
    text = file_path.read_text(encoding="utf-8-sig")
    decoder = json.JSONDecoder()
    idx = 0
    length = len(text)
    count = 0
    while idx < length:
        while idx < length and text[idx].isspace():
            idx += 1
        if idx >= length:
            break
        _, end = decoder.raw_decode(text, idx)
        count += 1
        idx = end
    return count


def sha256_file(file_path: Path) -> str:
    """Compute SHA-256 hex digest of a regular file."""
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_gzip_content(gz_path: Path) -> str:
    """Decompress a .gz file in streaming mode and compute SHA-256 of its content."""
    h = hashlib.sha256()
    with gzip.open(gz_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def get_es_count_for_file(es_url: str, user: str, password: str, es_source_path: str) -> int:
    """Query Elasticsearch for the number of indexed documents from this source_file."""
    query = {
        "query": {
            "term": {
                "source_file": es_source_path
            }
        }
    }
    res = es_request(es_url, "/app-logs-*/_count", user, password, payload=query)
    return int(res.get("count", 0))


def archive_one_file(
    src_file: Path,
    archive_dir: Path,
    es_url: str,
    es_user: str,
    es_password: str,
    es_source_prefix: str,
    min_age_seconds: int,
    dry_run: bool,
) -> str:
    """Validate and safely archive a single JSON log file."""
    filename = src_file.name
    gz_path = archive_dir / f"{filename}.gz"
    meta_path = archive_dir / f"{filename}.meta.json"
    es_source_path = f"{es_source_prefix.rstrip('/')}/{filename}"

    # 1. Duplicate Archive Prevention
    if gz_path.exists() or meta_path.exists():
        print(f"[SKIP] {filename}: already exists in archive ({gz_path.name}).")
        return "skipped_already_archived"

    # 2. Stability Check (avoid archiving a file still being written/read)
    age_seconds = time.time() - src_file.stat().st_mtime
    if age_seconds < min_age_seconds:
        print(f"[SKIP] {filename}: file modified {age_seconds:.0f}s ago (< {min_age_seconds}s safety window).")
        return "skipped_too_recent"

    # 3. Parse & Count Local Records
    try:
        file_records = count_json_records(src_file)
    except Exception as exc:
        print(f"[FAIL] {filename}: invalid JSON structure ({exc}). Keeping in processing/.")
        return "failed_invalid_json"

    if file_records == 0:
        print(f"[SKIP] {filename}: contains 0 records. Keeping in processing/.")
        return "skipped_empty"

    # 4. Verify Indexed Count in Elasticsearch
    es_records = get_es_count_for_file(es_url, es_user, es_password, es_source_path)
    if es_records != file_records:
        print(
            f"[HOLD] {filename}: count mismatch! file={file_records}, ES({es_source_path})={es_records}. "
            f"Refusing to archive."
        )
        return "held_count_mismatch"

    orig_size = src_file.stat().st_size
    if dry_run:
        print(
            f"[DRY-RUN OK] {filename}: verified {es_records}/{file_records} docs in ES "
            f"({orig_size:,} bytes) -> ready to compress & archive."
        )
        return "dry_run_ready"

    # 5. Compress Atomically (.tmp) & Verify Integrity (SHA-256 Round-Trip)
    orig_sha256 = sha256_file(src_file)
    gz_tmp = archive_dir / f"{filename}.gz.tmp"
    meta_tmp = archive_dir / f"{filename}.meta.json.tmp"

    with src_file.open("rb") as f_in, gzip.open(gz_tmp, "wb", compresslevel=6) as f_out:
        while True:
            chunk = f_in.read(1024 * 1024)
            if not chunk:
                break
            f_out.write(chunk)

    decompressed_sha256 = sha256_gzip_content(gz_tmp)
    if decompressed_sha256 != orig_sha256:
        gz_tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Checksum mismatch after gzip compression for {filename}!")

    gz_sha256 = sha256_file(gz_tmp)
    gz_size = gz_tmp.stat().st_size
    ratio = round(gz_size / orig_size, 4) if orig_size > 0 else 0.0

    # 6. Write Metadata Atomically & Remove from processing/
    metadata = {
        "original_filename": filename,
        "archived_filename": gz_path.name,
        "source_path": es_source_path,
        "archive_path": str(gz_path),
        "archived_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "original_size_bytes": orig_size,
        "compressed_size_bytes": gz_size,
        "compression_ratio": ratio,
        "sha256_original": orig_sha256,
        "sha256_compressed": gz_sha256,
        "record_count_file": file_records,
        "record_count_es": es_records,
        "status": "archived_verified",
    }

    meta_tmp.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    os.replace(gz_tmp, gz_path)
    os.replace(meta_tmp, meta_path)
    src_file.unlink()

    saved_pct = (1 - ratio) * 100
    print(
        f"[ARCHIVED] {filename} -> {gz_path.name} | docs={es_records} | "
        f"{orig_size/1024/1024:.2f}MB -> {gz_size/1024/1024:.2f}MB ({saved_pct:.1f}% saved) | "
        f"sha256={orig_sha256[:12]}..."
    )
    return "archived"


def main():
    parser = argparse.ArgumentParser(description="Safe Automated Log Archiver")
    parser.add_argument("--processing-dir", default=os.getenv("PROCESSING_DIR", "/data/processing"))
    parser.add_argument("--archive-dir", default=os.getenv("ARCHIVE_DIR", "/data/archive"))
    parser.add_argument("--es-url", default=os.getenv("ES_URL", "http://127.0.0.1:9200"))
    parser.add_argument("--es-user", default=os.getenv("ES_USER", "elastic"))
    parser.add_argument("--es-password", default=os.getenv("ELASTIC_PASSWORD", ""))
    parser.add_argument("--es-source-prefix", default=os.getenv("ES_SOURCE_PREFIX", "/data/processing"))
    parser.add_argument("--min-age-seconds", type=int, default=int(os.getenv("MIN_AGE_SECONDS", "60")))
    parser.add_argument("--dry-run", action="store_true", help="Validate only; do not compress or delete files.")
    args = parser.parse_args()

    if not args.es_password:
        print("ERROR: ELASTIC_PASSWORD env var or --es-password is required.", file=sys.stderr)
        sys.exit(1)

    proc_dir = Path(args.processing_dir)
    arch_dir = Path(args.archive_dir)
    arch_dir.mkdir(parents=True, exist_ok=True)

    # Check ES health before doing anything
    try:
        es_status = check_es_health(args.es_url, args.es_user, args.es_password)
        print(f"=== Archive Run Started | ES Health: {es_status} | Dry-Run: {args.dry_run} ===")
    except Exception as exc:
        print(f"ERROR: Cannot proceed, ES health check failed: {exc}", file=sys.stderr)
        sys.exit(2)

    json_files = sorted(proc_dir.glob("*.json"))
    if not json_files:
        print("No .json files found in processing directory.")
        return

    summary = {}
    for f in json_files:
        result = archive_one_file(
            src_file=f,
            archive_dir=arch_dir,
            es_url=args.es_url,
            es_user=args.es_user,
            es_password=args.es_password,
            es_source_prefix=args.es_source_prefix,
            min_age_seconds=args.min_age_seconds,
            dry_run=args.dry_run,
        )
        summary[result] = summary.get(result, 0) + 1

    print(f"=== Archive Run Finished | Summary: {json.dumps(summary)} ===")


if __name__ == "__main__":
    main()
