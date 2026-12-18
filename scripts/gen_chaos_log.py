#!/usr/bin/env python3
import argparse, json
from datetime import datetime, timedelta, timezone

parser = argparse.ArgumentParser()
parser.add_argument("--out", required=True)
parser.add_argument("--count", type=int, default=25000)
parser.add_argument("--prefix", default="chaos-s1")
parser.add_argument("--bad-every", type=int, default=0, help="Inject 1 broken JSON every N records")
args = parser.parse_args()

base_time = datetime(2025, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
with open(args.out, "w", encoding="utf-8", newline="\r\n") as f:
    for i in range(1, args.count + 1):
        if args.bad_every > 0 and i % args.bad_every == 0:
            f.write(f'{{\n  "id": "{args.prefix}-bad-{i}",\n  broken_json_record\n}}\n')
            continue
        ts = (base_time + timedelta(seconds=i)).strftime("%Y-%m-%dT%H:%M:%S.000000+00:00")
        rec = {
            "id": f"{args.prefix}-{i:06d}",
            "process_tag": "Performance.Metric.StatisticsPartial",
            "timestamp": ts,
            "log_type": "statisticsPartial ",
            "details": {
                "cpuSysTotal": round(5.0 + (i % 15), 2),
                "cpuProcTotal": 0.05,
                "memorySysUsePer": 35.0,
                "memoryProcWorkingSet": 405557248,
                "memoryProcPrivate": 540000000,
                "threadFreeWorker": 9995,
                "fail": 0,
            },
        }
        f.write(json.dumps(rec, indent=2) + "\n")
print(f"Generated {args.count} records -> {args.out}")
