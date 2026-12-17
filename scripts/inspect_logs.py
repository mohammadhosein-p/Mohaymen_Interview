import glob
import json
import os
from collections import Counter, defaultdict

INPUT_DIR = "D:/SRE_Log_Monitoring_Assessment_Pack/Input_Data"
files = sorted(glob.glob(os.path.join(INPUT_DIR, "*.json")))

decoder = json.JSONDecoder()
total_records = 0
unique_ids = set()
duplicate_ids = 0
missing_ids = 0

process_tags = Counter()
log_types = Counter()
root_schema = defaultdict(set)
details_schema = defaultdict(set)
samples_by_tag = {}
timestamps = []

print("=== FILE SUMMARY ===")
for path in files:
    name = os.path.basename(path)
    with open(path, "rb") as fb:
        raw = fb.read()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    has_crlf = b"\r\n" in raw[:200]
    text = raw.decode("utf-8-sig")

    idx = 0
    n = len(text)
    file_count = 0
    errors = 0

    while idx < n:
        while idx < n and text[idx].isspace():
            idx += 1
        if idx >= n:
            break
        try:
            obj, end = decoder.raw_decode(text, idx)
            idx = end
            file_count += 1
            total_records += 1

            rec_id = obj.get("id")
            if not rec_id:
                missing_ids += 1
            elif rec_id in unique_ids:
                duplicate_ids += 1
            else:
                unique_ids.add(rec_id)

            ptag = obj.get("process_tag")
            ltype = obj.get("log_type")
            process_tags[ptag] += 1
            log_types[ltype] += 1

            if obj.get("timestamp"):
                timestamps.append(obj["timestamp"])

            if ptag not in samples_by_tag:
                samples_by_tag[ptag] = obj

            for k, v in obj.items():
                root_schema[k].add(type(v).__name__)

            details = obj.get("details")
            if isinstance(details, dict):
                for dk, dv in details.items():
                    details_schema[dk].add(type(dv).__name__)
        except json.JSONDecodeError as e:
            errors += 1
            print(f"  [ERROR] {name} at pos {idx}: {e}")
            break

    print(f"{name}: records={file_count}, BOM={has_bom}, CRLF={has_crlf}, errors={errors}")

print("\n=== GLOBAL COUNTS ===")
print(f"Total records : {total_records}")
print(f"Unique IDs    : {len(unique_ids)}")
print(f"Duplicate IDs : {duplicate_ids}")
print(f"Missing IDs   : {missing_ids}")
if timestamps:
    print(f"Min timestamp : {min(timestamps)}")
    print(f"Max timestamp : {max(timestamps)}")

print("\n=== PROCESS TAGS ===")
for k, v in process_tags.most_common():
    print(f"  {k!r}: {v}")

print("\n=== LOG TYPES (raw repr) ===")
for k, v in log_types.most_common():
    print(f"  {k!r}: {v}")

print("\n=== ROOT FIELDS & TYPES ===")
for k in sorted(root_schema):
    print(f"  {k}: {sorted(root_schema[k])}")

print("\n=== DETAILS FIELDS & TYPES ===")
for k in sorted(details_schema):
    print(f"  details.{k}: {sorted(details_schema[k])}")

print("\n=== SAMPLE PER PROCESS_TAG (excluding already seen) ===")
for tag, sample in samples_by_tag.items():
    if tag not in ("log.rotation.Event", "Performance.Metric.StatisticsPartial"):
        print(f"\n--- Sample for {tag!r} ---")
        print(json.dumps(sample, indent=2, ensure_ascii=False))