#!/usr/bin/env python3
"""
Step 17: Automated Performance & Capacity Benchmark Harness
Measures all 9 required metrics from the assessment:
1. Ingestion Throughput (Events/sec)
2. End-to-End Ingestion Time (seconds)
3. Ingestion Latency (P50 / P95 / P99 + per-event processing ms)
4. Logstash CPU & Memory Usage
5. Elasticsearch CPU & Memory Usage
6. Queue Utilization (PQ %)
7. Indexing Rejections (ES write thread_pool rejected delta)
8. Storage Consumption (ES store.size MB & bytes/doc)
9. Final Data Integrity (doc count, unique IDs estimate, DLQ delta)
"""

import argparse
import base64
import json
import math
import os
import shutil
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def http_json(url: str, method: str = "GET", user: str = None, password: str = None, payload: dict = None, timeout: int = 15) -> dict:
    headers = {}
    if user:
        token = base64.b64encode(f"{user}:{password or ''}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {token}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def percentile(values: list, p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(float(s[int(k)]), 3)
    return round(float(s[f] * (c - k) + s[c] * (k - f)), 3)


def get_es_count(es_url: str, user: str, password: str, pattern: str) -> int:
    try:
        res = http_json(f"{es_url}/{pattern}/_count", user=user, password=password)
        return int(res.get("count", 0))
    except urllib.error.HTTPError:
        return 0


def get_es_node_stats(es_url: str, user: str, password: str) -> dict:
    stats = http_json(f"{es_url}/_nodes/stats/os,jvm,thread_pool,indices", user=user, password=password)
    node = next(iter(stats.get("nodes", {}).values()), {})
    return {
        "cpu_pct": float(node.get("os", {}).get("cpu", {}).get("percent", 0)),
        "heap_pct": float(node.get("jvm", {}).get("mem", {}).get("heap_used_percent", 0)),
        "heap_mb": round(node.get("jvm", {}).get("mem", {}).get("heap_used_in_bytes", 0) / 1024 / 1024, 1),
        "write_rejected": int(node.get("thread_pool", {}).get("write", {}).get("rejected", 0)),
        "index_total": int(node.get("indices", {}).get("indexing", {}).get("index_total", 0)),
        "index_time_ms": int(node.get("indices", {}).get("indexing", {}).get("index_time_in_millis", 0)),
    }


def get_ls_stats(ls_url: str) -> dict:
    stats = http_json(f"{ls_url}/_node/stats/process,jvm,pipelines")
    main_p = stats.get("pipelines", {}).get("main", {})
    ev = main_p.get("events", {})
    q = main_p.get("queue", {}).get("capacity", {})
    pq_size = int(q.get("queue_size_in_bytes", 0))
    pq_max = int(q.get("max_queue_size_in_bytes", 0))
    pq_pct = round((pq_size / pq_max) * 100.0, 2) if pq_max > 0 else 0.0
    return {
        "cpu_pct": float(stats.get("process", {}).get("cpu", {}).get("percent", 0)),
        "heap_pct": float(stats.get("jvm", {}).get("mem", {}).get("heap_used_percent", 0)),
        "heap_mb": round(stats.get("jvm", {}).get("mem", {}).get("heap_used_in_bytes", 0) / 1024 / 1024, 1),
        "events_in": int(ev.get("in", 0)),
        "events_out": int(ev.get("out", 0)),
        "duration_ms": int(ev.get("duration_in_millis", 0)),
        "pq_pct": pq_pct,
        "pq_mb": round(pq_size / 1024 / 1024, 2),
    }


def main():
    parser = argparse.ArgumentParser(description="Step 17 Performance Benchmark Runner")
    parser.add_argument("--label", required=True, help="e.g., baseline or tuned")
    parser.add_argument("--src-file", default="/opt/log-monitoring/data/perf_10x_staging.json")
    parser.add_argument("--processing-dir", default="/opt/log-monitoring/data/processing")
    parser.add_argument("--expected-count", type=int, default=208680)
    parser.add_argument("--es-url", default="http://127.0.0.1:9200")
    parser.add_argument("--ls-url", default="http://127.0.0.1:9600")
    parser.add_argument("--es-user", default="elastic")
    parser.add_argument("--es-password", default=os.getenv("ELASTIC_PASSWORD", "ChangeMe_Elastic_2026!"))
    parser.add_argument("--report-dir", default="/opt/log-monitoring/reports")
    parser.add_argument("--poll-interval", type=float, default=2.0)
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()

    es_url = args.es_url.rstrip("/")
    ls_url = args.ls_url.rstrip("/")
    src_path = Path(args.src_file)
    proc_dir = Path(args.processing_dir)
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)

    # 1. Clean previous benchmark indices & files
    print(f"=== Starting Performance Benchmark [{args.label}] ===")
    for old_f in proc_dir.glob("perf_*.json"):
        old_f.unlink()
    try:
        http_json(f"{es_url}/app-logs-2025.*", method="DELETE", user=args.es_user, password=args.es_password)
        print("Cleaned previous app-logs-2025.* indices.")
    except urllib.error.HTTPError:
        pass

    time.sleep(2)
    dlq_before = get_es_count(es_url, args.es_user, args.es_password, "logs-dlq-*")
    es_before = get_es_node_stats(es_url, args.es_user, args.es_password)
    ls_before = get_ls_stats(ls_url)

    # Capture active Logstash pipeline config
    ls_node_info = http_json(f"{ls_url}/_node/pipeline")
    pipe_cfg = ls_node_info.get("pipelines", {}).get("main", {})

    # 2. Copy staging file into processing/ with fresh inode (.tmp -> .json)
    run_id = f"perf_{args.label}_{int(time.time())}"
    tmp_dest = proc_dir / f"{run_id}.tmp"
    final_dest = proc_dir / f"{run_id}.json"
    print(f"Copying {src_path} ({src_path.stat().st_size/1024/1024:.1f} MB) -> {tmp_dest.name} ...")
    shutil.copy2(src_path, tmp_dest)

    # Atomic move starts the clock
    t0_epoch = time.time()
    t0_ms = int(t0_epoch * 1000)
    os.replace(tmp_dest, final_dest)
    print(f"Benchmark started at {datetime.now(timezone.utc).isoformat()} | Target: {args.expected_count:,} docs")

    samples = []
    interval_rates = []
    batch_latencies_ms = []
    prev_out = ls_before["events_out"]
    prev_dur = ls_before["duration_ms"]
    prev_t = t0_epoch
    first_doc_t = None
    done_t = None
    last_count = 0
    stable_ticks = 0

    while True:
        time.sleep(args.poll_interval)
        now = time.time()
        elapsed = now - t0_epoch
        cnt = get_es_count(es_url, args.es_user, args.es_password, "app-logs-2025.*")
        es_s = get_es_node_stats(es_url, args.es_user, args.es_password)
        ls_s = get_ls_stats(ls_url)

        d_out = ls_s["events_out"] - prev_out
        d_dur = ls_s["duration_ms"] - prev_dur
        dt = max(now - prev_t, 0.1)
        rate = d_out / dt
        if d_out > 0:
            interval_rates.append(rate)
            batch_latencies_ms.append(d_dur / d_out)

        if first_doc_t is None and cnt > 0:
            first_doc_t = now

        samples.append({
            "t": round(elapsed, 1),
            "es_docs": cnt,
            "rate_eps": round(rate, 1),
            "ls_cpu": ls_s["cpu_pct"],
            "ls_heap": ls_s["heap_pct"],
            "es_cpu": es_s["cpu_pct"],
            "es_heap": es_s["heap_pct"],
            "pq_pct": ls_s["pq_pct"],
            "rej": es_s["write_rejected"] - es_before["write_rejected"],
        })

        print(
            f"[{elapsed:5.1f}s] ES={cnt:7,d}/{args.expected_count:,d} | "
            f"rate={rate:6.0f}/s | LS CPU={ls_s['cpu_pct']:4.0f}% Heap={ls_s['heap_pct']:2.0f}% PQ={ls_s['pq_pct']:4.1f}% | "
            f"ES CPU={es_s['cpu_pct']:3.0f}% Heap={es_s['heap_pct']:2.0f}% Rej={es_s['write_rejected']-es_before['write_rejected']}"
        )

        prev_out = ls_s["events_out"]
        prev_dur = ls_s["duration_ms"]
        prev_t = now

        if cnt >= args.expected_count:
            done_t = now
            break

        if cnt > 0 and cnt == last_count:
            stable_ticks += 1
            if stable_ticks >= 15:
                print(f"Count stabilized at {cnt:,} for {stable_ticks * args.poll_interval:.0f}s; stopping poll.")
                done_t = now - (stable_ticks * args.poll_interval)
                break
        else:
            stable_ticks = 0
        last_count = cnt

        if elapsed > args.timeout:
            print("Timeout reached!")
            done_t = now
            break

    # Refresh indices to ensure accurate final counts and storage metrics
    try:
        http_json(f"{es_url}/app-logs-2025.*/_refresh", method="POST", user=args.es_user, password=args.es_password)
    except Exception:
        pass

    e2e_seconds = round(done_t - t0_epoch, 2)
    final_count = get_es_count(es_url, args.es_user, args.es_password, "app-logs-2025.*")
    dlq_after = get_es_count(es_url, args.es_user, args.es_password, "logs-dlq-*")
    es_after = get_es_node_stats(es_url, args.es_user, args.es_password)
    ls_after = get_ls_stats(ls_url)

    # Storage consumption of app-logs-2025.*
    idx_stats = http_json(f"{es_url}/app-logs-2025.*/_stats/store", user=args.es_user, password=args.es_password)
    store_bytes = int(idx_stats.get("_all", {}).get("total", {}).get("store", {}).get("size_in_bytes", 0))
    store_mb = round(store_bytes / 1024 / 1024, 2)

    # End-to-End Ingestion Latency P50/P95/P99 via ES percentiles on (ingested_at - T0)
    e2e_lat_percentiles = {}
    unique_ids_est = None
    try:
        agg_payload = {
            "size": 0,
            "aggs": {
                "e2e_latency_s": {
                    "percentiles": {
                        "script": {
                            "lang": "painless",
                            "params": {"t0": t0_ms},
                            "source": "(doc['ingested_at'].value.toInstant().toEpochMilli() - params.t0) / 1000.0",
                        },
                        "percents": [50, 95, 99],
                    }
                },
                "unique_ids": {"cardinality": {"field": "id", "precision_threshold": 40000}},
            },
        }
        agg_res = http_json(f"{es_url}/app-logs-2025.*/_search", method="POST", user=args.es_user, password=args.es_password, payload=agg_payload)
        vals = agg_res.get("aggregations", {}).get("e2e_latency_s", {}).get("values", {})
        e2e_lat_percentiles = {
            "p50_sec": round(float(vals.get("50.0", 0)), 2),
            "p95_sec": round(float(vals.get("95.0", 0)), 2),
            "p99_sec": round(float(vals.get("99.0", 0)), 2),
        }
        unique_ids_est = int(agg_res.get("aggregations", {}).get("unique_ids", {}).get("value", 0))
    except Exception as exc:
        e2e_lat_percentiles = {"error": str(exc)}

    delta_es_idx = max(es_after["index_total"] - es_before["index_total"], 1)
    delta_es_time = es_after["index_time_ms"] - es_before["index_time_ms"]
    delta_ls_out = max(ls_after["events_out"] - ls_before["events_out"], 1)
    delta_ls_dur = ls_after["duration_ms"] - ls_before["duration_ms"]

    report = {
        "label": args.label,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "pipeline_config": {
            "workers": pipe_cfg.get("workers"),
            "batch_size": pipe_cfg.get("batch_size"),
            "batch_delay": pipe_cfg.get("batch_delay"),
            "queue_type": pipe_cfg.get("queue_type"),
            "queue_checkpoint_writes": pipe_cfg.get("queue_checkpoint_writes"),
        },
        "dataset": {
            "file_size_mb": round(src_path.stat().st_size / 1024 / 1024, 2),
            "expected_records": args.expected_count,
        },
        "metrics": {
            "ingestion_throughput_avg_eps": round(final_count / max(e2e_seconds, 0.1), 1),
            "ingestion_throughput_peak_eps": round(max(interval_rates) if interval_rates else 0.0, 1),
            "end_to_end_ingestion_time_sec": e2e_seconds,
            "ingestion_latency_e2e_sojourn": e2e_lat_percentiles,
            "processing_latency_per_event_ms": {
                "logstash_avg_ms": round(delta_ls_dur / delta_ls_out, 3),
                "logstash_interval_p50_ms": percentile(batch_latencies_ms, 50),
                "logstash_interval_p95_ms": percentile(batch_latencies_ms, 95),
                "logstash_interval_p99_ms": percentile(batch_latencies_ms, 99),
                "es_indexing_avg_ms": round(delta_es_time / delta_es_idx, 3),
            },
            "logstash_cpu_percent": {
                "avg": round(sum(s["ls_cpu"] for s in samples) / max(len(samples), 1), 1),
                "max": round(max((s["ls_cpu"] for s in samples), default=0.0), 1),
            },
            "logstash_heap_percent": {
                "avg": round(sum(s["ls_heap"] for s in samples) / max(len(samples), 1), 1),
                "max": round(max((s["ls_heap"] for s in samples), default=0.0), 1),
            },
            "elasticsearch_cpu_percent": {
                "avg": round(sum(s["es_cpu"] for s in samples) / max(len(samples), 1), 1),
                "max": round(max((s["es_cpu"] for s in samples), default=0.0), 1),
            },
            "elasticsearch_heap_percent": {
                "avg": round(sum(s["es_heap"] for s in samples) / max(len(samples), 1), 1),
                "max": round(max((s["es_heap"] for s in samples), default=0.0), 1),
            },
            "queue_utilization_percent": {
                "avg": round(sum(s["pq_pct"] for s in samples) / max(len(samples), 1), 2),
                "max": round(max((s["pq_pct"] for s in samples), default=0.0), 2),
            },
            "indexing_rejections_delta": es_after["write_rejected"] - es_before["write_rejected"],
            "storage_consumption": {
                "es_store_mb": store_mb,
                "raw_input_mb": round(src_path.stat().st_size / 1024 / 1024, 2),
                "compression_vs_raw_ratio": round(store_mb / max(src_path.stat().st_size / 1024 / 1024, 0.1), 3),
                "bytes_per_doc": round(store_bytes / max(final_count, 1), 1),
            },
            "final_data_integrity": {
                "expected_docs": args.expected_count,
                "actual_docs": final_count,
                "missing_docs": args.expected_count - final_count,
                "dlq_delta": dlq_after - dlq_before,
                "unique_ids_cardinality_est": unique_ids_est,
                "integrity_pass": (final_count == args.expected_count and (dlq_after - dlq_before) == 0),
            },
        },
        "samples_count": len(samples),
    }

    report_path = report_dir / f"perf_{args.label}.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    # Remove the processed perf file from processing/ to keep dir tidy
    final_dest.unlink(missing_ok=True)

    print("\n================ BENCHMARK SUMMARY ================")
    print(json.dumps(report["metrics"], indent=2))
    print(f"Saved full report -> {report_path}")


if __name__ == "__main__":
    main()
