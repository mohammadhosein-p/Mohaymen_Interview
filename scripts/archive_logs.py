#!/usr/bin/env python3
"""
Automated Log Archive Manager (Steps 6 & 12)
- Validates ES cluster health, local JSON records, indexed ES count, and DLQ failed count.
- Refuses to mark a file as fully successful or delete it if failed_records > 0.
- Compresses atomically (.gz.tmp -> .gz), verifies round-trip SHA-256 checksum,
  writes full audit metadata (.meta.json with start/end processing times & failed count),
  and cleans exact SHA-256 duplicates safely while flagging content conflicts.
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
    health = es_request(es_url, "/_cluster/health", user, password)
    status = health.get("status", "unknown")
    if status not in ("green", "yellow"):
        raise RuntimeError(f"Elasticsearch cluster status is '{status}' (refusing to archive).")
    return status


def count_json_records(file_path: Path) -> int:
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
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_gzip_content(gz_path: Path) -> str:
    h = hashlib.sha256()
    with gzip.open(gz_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def get_es_stats_for_file(es_url: str, user: str, password: str, es_source_path: str) -> tuple:
    """Return (successful_docs, failed_dlq_docs, proc_start_iso, proc_end_iso)."""
    query = {
        "size": 0,
        "track_total_hits": True,
        "query": {"term": {"source_file": es_source_path}},
        "aggs": {
            "proc_start": {"min": {"field": "ingested_at"}},
            "proc_end": {"max": {"field": "ingested_at"}},
        },
    }
    res = es_request(es_url, "/app-logs-*/_search", user, password, payload=query)
    success_cnt = int(res.get("hits", {}).get("total", {}).get("value", 0))
    aggs = res.get("aggregations", {})
    start_str = aggs.get("proc_start", {}).get("value_as_string")
    end_str = aggs.get("proc_end", {}).get("value_as_string")

    dlq_cnt = 0
    try:
        dlq_res = es_request(
            es_url,
            "/logs-dlq-*/_count",
            user,
            password,
            payload={"query": {"term": {"source_file": es_source_path}}},
        )
        dlq_cnt = int(dlq_res.get("count", 0))
    except urllib.error.HTTPError:
        dlq_cnt = 0

    return success_cnt, dlq_cnt, start_str, end_str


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
    filename = src_file.name
    gz_path = archive_dir / f"{filename}.gz"
    meta_path = archive_dir / f"{filename}.meta.json"
    es_source_path = f"{es_source_prefix.rstrip('/')}/{filename}"

    # 1. Duplicate Archive Prevention (SHA-256 verified cleanup)
    if gz_path.exists() or meta_path.exists():
        if meta_path.exists():
            saved_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if sha256_file(src_file) == saved_meta.get("sha256_original"):
                if not dry_run:
                    src_file.unlink()
                print(f"[DUPLICATE REMOVED] {filename}: exact SHA-256 match with archive -> removed from processing/.")
                return "removed_exact_duplicate"
            print(f"[CONFLICT] {filename}: same name in archive but DIFFERENT SHA-256! Keeping in processing/.")
            return "conflict_different_content"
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

    # 4. Verify Indexed Count & Failed DLQ Records in Elasticsearch
    es_records, failed_records, proc_start, proc_end = get_es_stats_for_file(
        es_url, es_user, es_password, es_source_path
    )

    if failed_records > 0:
        print(
            f"[HOLD] {filename}: found {failed_records} failed record(s) in logs-dlq-* "
            f"(success={es_records}, file={file_records}). Refusing to mark complete or delete."
        )
        return "held_failed_records"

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
            f"(failed={failed_records}, {orig_size:,} bytes) -> ready to compress & archive."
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

    # 6. Write Full Audit Metadata Atomically & Remove from processing/
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    metadata = {
        "file_name": filename,
        "original_filename": filename,
        "archived_filename": gz_path.name,
        "source_path": es_source_path,
        "archive_path": str(gz_path),
        "processing_status": "archived_verified",
        "status": "archived_verified",
        "total_records": file_records,
        "successful_records": es_records,
        "failed_records": failed_records,
        "processing_start_time": proc_start or now_iso,
        "processing_end_time": proc_end or now_iso,
        "archived_at": now_iso,
        "original_size_bytes": orig_size,
        "compressed_size_bytes": gz_size,
        "compression_ratio": ratio,
        "checksum_algorithm": "sha256",
        "sha256_original": orig_sha256,
        "sha256_compressed": gz_sha256,
    }

    meta_tmp.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    os.replace(gz_tmp, gz_path)
    os.replace(meta_tmp, meta_path)
    src_file.unlink()

    saved_pct = (1 - ratio) * 100
    print(
        f"[ARCHIVED] {filename} -> {gz_path.name} | ok={es_records} fail={failed_records} | "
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
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.es_password:
        print("ERROR: ELASTIC_PASSWORD env var or --es-password is required.", file=sys.stderr)
        sys.exit(1)

    proc_dir = Path(args.processing_dir)
    arch_dir = Path(args.archive_dir)
    arch_dir.mkdir(parents=True, exist_ok=True)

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
