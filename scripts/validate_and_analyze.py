#!/usr/bin/env python3
"""
Step 4 (Data Validation) & Step 19 (Operational Incident Analysis)
Queries Elasticsearch directly, prints a structured report, and saves raw JSON evidence.
"""

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta

TEHRAN_TZ = timezone(timedelta(hours=3, minutes=30))


def es_request(es_url, user, password, path, payload=None):
    url = f"{es_url.rstrip('/')}/{path.lstrip('/')}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Basic {token}",
    }
    req = urllib.request.Request(
        url, data=data, headers=headers, method="POST" if data else "GET"
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fmt_mb(b):
    return f"{b / (1024 * 1024):.1f} MB" if b is not None else "N/A"


def fmt_tehran(ms):
    return datetime.fromtimestamp(ms / 1000.0, tz=TEHRAN_TZ).strftime("%Y-%m-%d %H:%M:%S+03:30")


def run_validation(es_url, user, password):
    total_docs = es_request(es_url, user, password, "app-logs-*/_count")["count"]
    try:
        dlq_docs = es_request(es_url, user, password, "logs-dlq-*/_count")["count"]
    except urllib.error.HTTPError:
        dlq_docs = 0

    agg_res = es_request(
        es_url,
        user,
        password,
        "app-logs-*/_search?size=0",
        {
            "aggs": {
                "by_tag": {"terms": {"field": "process_tag", "size": 10}},
                "by_log_type": {"terms": {"field": "log_type", "size": 10}},
                "unique_ids": {
                    "cardinality": {"field": "id", "precision_threshold": 40000}
                },
                "by_source_file": {
                    "terms": {"field": "source_file", "size": 10},
                    "aggs": {
                        "min_ingested": {"min": {"field": "ingested_at"}},
                        "max_ingested": {"max": {"field": "ingested_at"}},
                    },
                },
            }
        },
    )["aggregations"]

    gc_sample = es_request(
        es_url,
        user,
        password,
        "app-logs-*/_search",
        {
            "size": 1,
            "query": {"term": {"process_tag": "Performance.GC.StatisticsPartial"}},
            "sort": [{"@timestamp": "asc"}],
        },
    )["hits"]["hits"]

    rot_sample = es_request(
        es_url,
        user,
        password,
        "app-logs-*/_search",
        {
            "size": 1,
            "query": {"term": {"process_tag": "log.rotation.Event"}},
            "sort": [{"@timestamp": "asc"}],
        },
    )["hits"]["hits"]

    return {
        "total_docs": total_docs,
        "dlq_docs": dlq_docs,
        "unique_ids_est": agg_res["unique_ids"]["value"],
        "by_tag": agg_res["by_tag"]["buckets"],
        "by_log_type": agg_res["by_log_type"]["buckets"],
        "by_source_file": agg_res["by_source_file"]["buckets"],
        "gc_sample": gc_sample[0]["_source"] if gc_sample else None,
        "rotation_sample": rot_sample[0]["_source"] if rot_sample else None,
    }


def run_analysis(es_url, user, password):
    # 1. Global stats for Metric logs (CPU, Memory, Threads, Fail count)
    metric_stats = es_request(
        es_url,
        user,
        password,
        "app-logs-*/_search?size=0",
        {
            "query": {"term": {"process_tag": "Performance.Metric.StatisticsPartial"}},
            "aggs": {
                "cpu_sys": {"stats": {"field": "details.cpuSysTotal"}},
                "cpu_sys_pct": {
                    "percentiles": {"field": "details.cpuSysTotal", "percents": [50, 95, 99]}
                },
                "cpu_proc": {"stats": {"field": "details.cpuProcTotal"}},
                "cpu_proc_pct": {
                    "percentiles": {"field": "details.cpuProcTotal", "percents": [50, 95, 99]}
                },
                "mem_sys_per": {"stats": {"field": "details.memorySysUsePer"}},
                "mem_ws": {"stats": {"field": "details.memoryProcWorkingSet"}},
                "mem_priv": {"stats": {"field": "details.memoryProcPrivate"}},
                "mem_gc_total": {"stats": {"field": "details.memoryProcGCTotal"}},
                "threads_free": {"stats": {"field": "details.threadFreeWorker"}},
                "threads_io": {"stats": {"field": "details.threadCompletionPort"}},
                "fail_sum": {"sum": {"field": "details.fail"}},
                "hourly": {
                    "date_histogram": {
                        "field": "@timestamp",
                        "fixed_interval": "1h",
                        "time_zone": "+03:30",
                    },
                    "aggs": {
                        "avg_cpu_sys": {"avg": {"field": "details.cpuSysTotal"}},
                        "max_cpu_sys": {"max": {"field": "details.cpuSysTotal"}},
                        "avg_cpu_proc": {"avg": {"field": "details.cpuProcTotal"}},
                        "max_cpu_proc": {"max": {"field": "details.cpuProcTotal"}},
                        "avg_mem_sys_per": {"avg": {"field": "details.memorySysUsePer"}},
                        "avg_mem_ws": {"avg": {"field": "details.memoryProcWorkingSet"}},
                        "avg_mem_priv": {"avg": {"field": "details.memoryProcPrivate"}},
                        "min_threads_free": {"min": {"field": "details.threadFreeWorker"}},
                    },
                },
                "daily": {
                    "date_histogram": {
                        "field": "@timestamp",
                        "calendar_interval": "1d",
                        "time_zone": "+03:30",
                    },
                    "aggs": {
                        "avg_cpu_sys": {"avg": {"field": "details.cpuSysTotal"}},
                        "max_cpu_sys": {"max": {"field": "details.cpuSysTotal"}},
                        "avg_cpu_proc": {"avg": {"field": "details.cpuProcTotal"}},
                        "max_cpu_proc": {"max": {"field": "details.cpuProcTotal"}},
                        "avg_mem_sys_per": {"avg": {"field": "details.memorySysUsePer"}},
                        "max_mem_sys_per": {"max": {"field": "details.memorySysUsePer"}},
                        "avg_mem_ws": {"avg": {"field": "details.memoryProcWorkingSet"}},
                        "max_mem_ws": {"max": {"field": "details.memoryProcWorkingSet"}},
                        "avg_mem_priv": {"avg": {"field": "details.memoryProcPrivate"}},
                        "max_mem_priv": {"max": {"field": "details.memoryProcPrivate"}},
                        "avg_mem_gc": {"avg": {"field": "details.memoryProcGCTotal"}},
                        "min_threads_free": {"min": {"field": "details.threadFreeWorker"}},
                    },
                },
            },
        },
    )["aggregations"]

    # 2. Top 5 peak CPU Sys and CPU Proc events
    top_cpu_sys = es_request(
        es_url,
        user,
        password,
        "app-logs-*/_search",
        {
            "size": 5,
            "query": {"term": {"process_tag": "Performance.Metric.StatisticsPartial"}},
            "sort": [{"details.cpuSysTotal": "desc"}],
            "_source": [
                "timestamp",
                "details.cpuSysTotal",
                "details.cpuProcTotal",
                "details.memorySysUsePer",
                "details.memoryProcWorkingSet",
                "details.threadFreeWorker",
            ],
        },
    )["hits"]["hits"]

    top_cpu_proc = es_request(
        es_url,
        user,
        password,
        "app-logs-*/_search",
        {
            "size": 5,
            "query": {"term": {"process_tag": "Performance.Metric.StatisticsPartial"}},
            "sort": [{"details.cpuProcTotal": "desc"}],
            "_source": [
                "timestamp",
                "details.cpuProcTotal",
                "details.cpuSysTotal",
                "details.memoryProcWorkingSet",
                "details.memoryProcPrivate",
                "details.threadFreeWorker",
            ],
        },
    )["hits"]["hits"]

    lowest_threads = es_request(
        es_url,
        user,
        password,
        "app-logs-*/_search",
        {
            "size": 5,
            "query": {"term": {"process_tag": "Performance.Metric.StatisticsPartial"}},
            "sort": [{"details.threadFreeWorker": "asc"}],
            "_source": [
                "timestamp",
                "details.threadFreeWorker",
                "details.threadCompletionPort",
                "details.cpuProcTotal",
                "details.cpuSysTotal",
            ],
        },
    )["hits"]["hits"]

    # 3. GC analysis
    gc_aggs = es_request(
        es_url,
        user,
        password,
        "app-logs-*/_search?size=0",
        {
            "query": {"term": {"process_tag": "Performance.GC.StatisticsPartial"}},
            "aggs": {
                "by_reason": {"terms": {"field": "details.reason", "size": 20}},
                "by_generation": {"terms": {"field": "details.generation", "size": 10}},
                "gen0": {"stats": {"field": "details.gen0Size"}},
                "gen1": {"stats": {"field": "details.gen1Size"}},
                "gen2": {"stats": {"field": "details.gen2Size"}},
                "loh": {"stats": {"field": "details.LOHSize"}},
                "daily_gc": {
                    "date_histogram": {
                        "field": "@timestamp",
                        "calendar_interval": "1d",
                        "time_zone": "+03:30",
                    },
                    "aggs": {
                        "avg_gen2": {"avg": {"field": "details.gen2Size"}},
                        "avg_loh": {"avg": {"field": "details.LOHSize"}},
                    },
                },
                "hourly_gc": {
                    "date_histogram": {
                        "field": "@timestamp",
                        "fixed_interval": "1h",
                        "time_zone": "+03:30",
                    }
                },
            },
        },
    )["aggregations"]

    # 4. Gap detection on Metric events via search_after
    timestamps_ms = []
    search_after = None
    while True:
        body = {
            "size": 5000,
            "query": {"term": {"process_tag": "Performance.Metric.StatisticsPartial"}},
            "sort": [{"@timestamp": "asc"}, {"id": "asc"}],
            "_source": False,
        }
        if search_after:
            body["search_after"] = search_after
        hits = es_request(es_url, user, password, "app-logs-*/_search", body)["hits"]["hits"]
        if not hits:
            break
        for h in hits:
            timestamps_ms.append(h["sort"][0])
        search_after = hits[-1]["sort"]

    deltas = []
    gaps = []
    for i in range(1, len(timestamps_ms)):
        diff_sec = (timestamps_ms[i] - timestamps_ms[i - 1]) / 1000.0
        deltas.append(diff_sec)
        if diff_sec > 30.0:
            gaps.append(
                {
                    "from": fmt_tehran(timestamps_ms[i - 1]),
                    "to": fmt_tehran(timestamps_ms[i]),
                    "gap_seconds": round(diff_sec, 2),
                }
            )
    deltas_sorted = sorted(deltas)
    n = len(deltas_sorted)
    gap_summary = {
        "metric_count_checked": len(timestamps_ms),
        "min_interval_sec": round(deltas_sorted[0], 3) if n else None,
        "median_interval_sec": round(deltas_sorted[n // 2], 3) if n else None,
        "p95_interval_sec": round(deltas_sorted[int(n * 0.95)], 3) if n else None,
        "max_interval_sec": round(deltas_sorted[-1], 3) if n else None,
        "gaps_over_30s_count": len(gaps),
        "top_10_gaps": sorted(gaps, key=lambda x: x["gap_seconds"], reverse=True)[:10],
    }

    return {
        "metric_stats": metric_stats,
        "top_cpu_sys": [h["_source"] for h in top_cpu_sys],
        "top_cpu_proc": [h["_source"] for h in top_cpu_proc],
        "lowest_threads": [h["_source"] for h in lowest_threads],
        "gc_aggs": gc_aggs,
        "gap_summary": gap_summary,
    }


def main():
    parser = argparse.ArgumentParser(description="Validate ES data and extract incident analysis metrics.")
    parser.add_argument("--es-url", default=os.getenv("ES_URL", "http://127.0.0.1:9200"))
    parser.add_argument("--es-user", default=os.getenv("ES_USER", "elastic"))
    parser.add_argument("--es-password", default=os.getenv("ES_PASSWORD"))
    parser.add_argument("--out", default="/opt/log-monitoring/evidence/validation_and_analysis.json")
    args = parser.parse_args()

    if not args.es_password:
        print("ERROR: Set ES_PASSWORD env var or pass --es-password.", file=sys.stderr)
        sys.exit(1)

    val = run_validation(args.es_url, args.es_user, args.es_password)
    ana = run_analysis(args.es_url, args.es_user, args.es_password)

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"validation": val, "analysis": ana}, f, indent=2, ensure_ascii=False)

    print("================ 1. DATA VALIDATION ================")
    print(f"Total app-logs-* docs : {val['total_docs']}")
    print(f"Unique IDs (exact)    : {val['unique_ids_est']}")
    print(f"DLQ docs              : {val['dlq_docs']}")
    print("By process_tag:")
    for b in val["by_tag"]:
        print(f"  - {b['key']}: {b['doc_count']}")
    print("By log_type:")
    for b in val["by_log_type"]:
        print(f"  - {b['key']!r}: {b['doc_count']}")
    print("By source_file (count & batch ingestion span):")
    for b in val["by_source_file"]:
        span = (b["max_ingested"]["value"] - b["min_ingested"]["value"]) / 1000.0
        print(f"  - {b['key']}: {b['doc_count']} docs (ingested span: {span:.1f}s)")
    print(f"GC sample ID          : {val['gc_sample']['id']} @ {val['gc_sample']['timestamp']}")
    print(f"Rotation sample ID    : {val['rotation_sample']['id']} @ {val['rotation_sample']['timestamp']}")

    ms = ana["metric_stats"]
    print("\n================ 2. CPU & MEMORY SUMMARY ================")
    print(
        f"System CPU (%)  -> avg={ms['cpu_sys']['avg']:.2f}, p95={ms['cpu_sys_pct']['values']['95.0']:.2f}, "
        f"p99={ms['cpu_sys_pct']['values']['99.0']:.2f}, max={ms['cpu_sys']['max']:.2f}"
    )
    print(
        f"Process CPU (%) -> avg={ms['cpu_proc']['avg']:.2f}, p95={ms['cpu_proc_pct']['values']['95.0']:.2f}, "
        f"p99={ms['cpu_proc_pct']['values']['99.0']:.2f}, max={ms['cpu_proc']['max']:.2f}"
    )
    print(
        f"System Mem (%)  -> min={ms['mem_sys_per']['min']:.2f}, avg={ms['mem_sys_per']['avg']:.2f}, "
        f"max={ms['mem_sys_per']['max']:.2f}"
    )
    print(
        f"Working Set     -> min={fmt_mb(ms['mem_ws']['min'])}, avg={fmt_mb(ms['mem_ws']['avg'])}, "
        f"max={fmt_mb(ms['mem_ws']['max'])}"
    )
    print(
        f"Private Mem     -> min={fmt_mb(ms['mem_priv']['min'])}, avg={fmt_mb(ms['mem_priv']['avg'])}, "
        f"max={fmt_mb(ms['mem_priv']['max'])}"
    )
    print(
        f"GC Heap Total   -> min={fmt_mb(ms['mem_gc_total']['min'])}, avg={fmt_mb(ms['mem_gc_total']['avg'])}, "
        f"max={fmt_mb(ms['mem_gc_total']['max'])}"
    )
    print(
        f"Free Workers    -> min={int(ms['threads_free']['min'])}, avg={ms['threads_free']['avg']:.1f}, "
        f"max={int(ms['threads_free']['max'])} | IO CompletionPort min={int(ms['threads_io']['min'])}"
    )
    print(f"Total details.fail sum: {int(ms['fail_sum']['value'])}")

    print("\n================ 3. DAILY TREND (TEHRAN +03:30) ================")
    for d in ms["daily"]["buckets"]:
        print(
            f"  {d['key_as_string'][:10]} (n={d['doc_count']}): "
            f"SysCPU avg/max={d['avg_cpu_sys']['value']:.2f}/{d['max_cpu_sys']['value']:.2f}%, "
            f"ProcCPU avg/max={d['avg_cpu_proc']['value']:.2f}/{d['max_cpu_proc']['value']:.2f}%, "
            f"SysMem avg={d['avg_mem_sys_per']['value']:.2f}%, "
            f"WS avg={fmt_mb(d['avg_mem_ws']['value'])}, "
            f"Priv avg={fmt_mb(d['avg_mem_priv']['value'])}, "
            f"MinWorkers={int(d['min_threads_free']['value'])}"
        )

    print("\n================ 4. TOP 8 BUSIEST HOURS (BY AVG SYS CPU) ================")
    top_hours = sorted(
        [h for h in ms["hourly"]["buckets"] if h["doc_count"] > 0],
        key=lambda x: x["avg_cpu_sys"]["value"],
        reverse=True,
    )[:8]
    for h in top_hours:
        print(
            f"  {h['key_as_string']}: SysCPU avg/max={h['avg_cpu_sys']['value']:.2f}/{h['max_cpu_sys']['value']:.2f}%, "
            f"ProcCPU avg/max={h['avg_cpu_proc']['value']:.2f}/{h['max_cpu_proc']['value']:.2f}%, "
            f"MinWorkers={int(h['min_threads_free']['value'])}"
        )

    print("\n================ 5. TOP 5 SINGLE CPU SPIKES ================")
    print("Top System CPU:")
    for r in ana["top_cpu_sys"]:
        d = r["details"]
        print(f"  {r['timestamp']} | SysCPU={d['cpuSysTotal']:.2f}% | ProcCPU={d['cpuProcTotal']:.2f}% | FreeWorkers={d['threadFreeWorker']}")
    print("Top Process CPU:")
    for r in ana["top_cpu_proc"]:
        d = r["details"]
        print(f"  {r['timestamp']} | ProcCPU={d['cpuProcTotal']:.2f}% | SysCPU={d['cpuSysTotal']:.2f}% | WS={fmt_mb(d['memoryProcWorkingSet'])} | FreeWorkers={d['threadFreeWorker']}")
    print("Lowest Free Worker Threads:")
    for r in ana["lowest_threads"]:
        d = r["details"]
        print(f"  {r['timestamp']} | FreeWorkers={d['threadFreeWorker']} | CompletionPort={d['threadCompletionPort']} | ProcCPU={d['cpuProcTotal']:.2f}%")

    gc = ana["gc_aggs"]
    print("\n================ 6. GARBAGE COLLECTION SUMMARY ================")
    print("By reason:", [(b["key"], b["doc_count"]) for b in gc["by_reason"]["buckets"]])
    print("By generation:", [(b["key"], b["doc_count"]) for b in gc["by_generation"]["buckets"]])
    print(
        f"Gen2 avg/max={fmt_mb(gc['gen2']['avg'])}/{fmt_mb(gc['gen2']['max'])} | "
        f"LOH avg/max={fmt_mb(gc['loh']['avg'])}/{fmt_mb(gc['loh']['max'])}"
    )
    print("Daily GC counts:")
    for d in gc["daily_gc"]["buckets"]:
        if d["doc_count"] > 0:
            print(
                f"  {d['key_as_string'][:10]}: count={d['doc_count']}, "
                f"avg_gen2={fmt_mb(d['avg_gen2']['value'])}, avg_loh={fmt_mb(d['avg_loh']['value'])}"
            )

    gs = ana["gap_summary"]
    print("\n================ 7. LOG INTERVAL & GAP DETECTION ================")
    print(
        f"Checked={gs['metric_count_checked']} | min={gs['min_interval_sec']}s | "
        f"median={gs['median_interval_sec']}s | p95={gs['p95_interval_sec']}s | "
        f"max={gs['max_interval_sec']}s | gaps>30s={gs['gaps_over_30s_count']}"
    )
    for g in gs["top_10_gaps"]:
        print(f"  GAP {g['gap_seconds']}s: {g['from']}  -->  {g['to']}")

    print(f"\nRaw evidence saved to: {args.out}")


if __name__ == "__main__":
    main()
