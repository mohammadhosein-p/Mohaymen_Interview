#!/usr/bin/env python3
"""
Step 17: 10x Performance Dataset Generator
Reads the 4 real input log files from incoming/ (read-only, unmodified),
replicates them N times (default 10x = 208,680 records, ~390 MB),
assigns a globally unique `id` to every record (preventing deduplication bias),
and shifts year 2023 -> 2025 so benchmark indices stay isolated from production data.
"""

import argparse
import json
from pathlib import Path


def parse_records(file_path: Path) -> list:
    text = file_path.read_text(encoding="utf-8-sig")
    decoder = json.JSONDecoder()
    idx = 0
    length = len(text)
    records = []
    while idx < length:
        while idx < length and text[idx].isspace():
            idx += 1
        if idx >= length:
            break
        obj, end = decoder.raw_decode(text, idx)
        records.append(obj)
        idx = end
    return records


def main():
    parser = argparse.ArgumentParser(description="Generate 10x performance test dataset from real logs")
    parser.add_argument("--incoming-dir", default="/opt/log-monitoring/data/incoming")
    parser.add_argument("--out", default="/opt/log-monitoring/data/perf_10x_staging.json")
    parser.add_argument("--multiplier", type=int, default=10)
    args = parser.parse_args()

    inc_dir = Path(args.incoming_dir)
    source_files = sorted(inc_dir.glob("2023110*.json"))
    if len(source_files) != 4:
        raise SystemExit(f"Expected 4 original files (20231101-20231104.json), found {len(source_files)} in {inc_dir}")

    base_records = []
    base_bytes = 0
    for sf in source_files:
        base_bytes += sf.stat().st_size
        recs = parse_records(sf)
        base_records.extend(recs)
        print(f"Loaded {sf.name}: {len(recs):,} records ({sf.stat().st_size / 1024 / 1024:.2f} MB)")

    print(f"Base total: {len(base_records):,} records ({base_bytes / 1024 / 1024:.2f} MB)")
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Pre-shift timestamps 2023 -> 2025 on base records in memory
    for rec in base_records:
        ts = rec.get("timestamp")
        if isinstance(ts, str) and ts.startswith("2023-"):
            rec["timestamp"] = "2025-" + ts[5:]

    total_written = 0
    with out_path.open("w", encoding="utf-8", newline="\r\n") as out_f:
        for copy_idx in range(1, args.multiplier + 1):
            suffix = f"-p{copy_idx:02d}"
            for rec in base_records:
                orig_id = rec["id"]
                rec["id"] = f"{orig_id}{suffix}"
                out_f.write(json.dumps(rec, indent=2) + "\n")
                rec["id"] = orig_id
                total_written += 1
            print(f"  Written copy {copy_idx}/{args.multiplier} ({total_written:,} records so far)...")

    out_mb = out_path.stat().st_size / 1024 / 1024
    print(f"DONE: {total_written:,} unique records -> {out_path} ({out_mb:.2f} MB, {out_mb / (base_bytes/1024/1024):.2f}x volume)")


if __name__ == "__main__":
    main()
