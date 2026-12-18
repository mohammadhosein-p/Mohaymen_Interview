#!/usr/bin/env python3
"""
ELK Prometheus Exporter (Steps 11 & 18)
Covers all 11 required self-monitoring metrics:
1. Input Event Rate (elk_logstash_events_in_total)
2. Output Event Rate (elk_logstash_events_out_total)
3. Failed Event Rate (elk_elasticsearch_dlq_docs_total, elk_service_dlq_errors_window, elk_logstash_dlq_events_total)
4. Queue Utilization (elk_logstash_pq_used_percent)
5. Pipeline Processing Time (elk_logstash_pipeline_duration_ms_total)
6. Elasticsearch Cluster Health (elk_elasticsearch_cluster_status)
7. Indexing Rejections (elk_elasticsearch_indexing_rejections_total)
8. JVM Heap Usage (elk_elasticsearch_jvm_heap_percent, elk_logstash_jvm_heap_percent)
9. Disk Utilization (elk_elasticsearch_disk_used_percent)
10. Component Availability (elk_elasticsearch_up, elk_logstash_up)
11. Archive Backlog (elk_archive_backlog_files, elk_archive_backlog_bytes)
"""

import base64
import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


ES_URL = os.getenv("ES_URL", "http://elasticsearch:9200").rstrip("/")
ES_USER = os.getenv("ES_USER", "elastic")
ES_PASSWORD = os.getenv("ELASTIC_PASSWORD", "")
LOGSTASH_URL = os.getenv("LOGSTASH_URL", "http://logstash-metrics:9600").rstrip("/")
PROCESSING_DIR = Path(os.getenv("PROCESSING_DIR", "/data/processing"))
LOOKBACK_MINUTES = int(os.getenv("LOOKBACK_MINUTES", "15"))
LISTEN_PORT = int(os.getenv("EXPORTER_PORT", "9114"))


def http_json(url: str, method: str = "GET", auth: bool = False, payload: dict = None, timeout: int = 5) -> dict:
    headers = {}
    if auth and ES_USER:
        token = base64.b64encode(f"{ES_USER}:{ES_PASSWORD}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {token}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
        return json.loads(body) if body else {}


def build_metrics() -> str:
    lines = []

    def add(name: str, value, mtype: str, help_text: str):
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} {mtype}")
        lines.append(f"{name} {value}")

    # 1. Archive Backlog Metrics (independent of ES & Logstash)
    backlog_files = 0
    backlog_bytes = 0
    try:
        if PROCESSING_DIR.exists():
            for p in PROCESSING_DIR.glob("*.json"):
                if p.is_file():
                    backlog_files += 1
                    backlog_bytes += p.stat().st_size
    except Exception:
        pass
    add("elk_archive_backlog_files", backlog_files, "gauge", "Number of .json files waiting in processing directory")
    add("elk_archive_backlog_bytes", backlog_bytes, "gauge", "Total bytes of .json files waiting in processing directory")

    # 2. Elasticsearch Infrastructure & Service Metrics
    try:
        health = http_json(f"{ES_URL}/_cluster/health", auth=True)
        es_status = health.get("status", "red")
        status_map = {"green": 0, "yellow": 1, "red": 2}
        unassigned = int(health.get("unassigned_shards", 0))

        nodes_stats = http_json(f"{ES_URL}/_nodes/stats/os,jvm,fs,thread_pool", auth=True)
        node = next(iter(nodes_stats.get("nodes", {}).values()), {})

        es_cpu = float(node.get("os", {}).get("cpu", {}).get("percent", 0))
        es_heap = float(node.get("jvm", {}).get("mem", {}).get("heap_used_percent", 0))
        write_rejected = int(node.get("thread_pool", {}).get("write", {}).get("rejected", 0))

        fs_total = node.get("fs", {}).get("total", {})
        disk_total = int(fs_total.get("total_in_bytes", 0))
        disk_avail = int(fs_total.get("available_in_bytes", 0))
        disk_used_pct = round(((disk_total - disk_avail) / disk_total) * 100.0, 2) if disk_total > 0 else 0.0

        app_cnt = int(http_json(f"{ES_URL}/app-logs-*/_count", auth=True).get("count", 0))
        dlq_cnt = int(http_json(f"{ES_URL}/logs-dlq-*/_count", auth=True).get("count", 0))

        add("elk_elasticsearch_up", 1, "gauge", "1 if Elasticsearch API is reachable, 0 otherwise")
        add("elk_elasticsearch_cluster_status", status_map.get(es_status, 2), "gauge", "Cluster health: 0=green, 1=yellow, 2=red")
        add("elk_elasticsearch_unassigned_shards", unassigned, "gauge", "Number of unassigned shards")
        add("elk_elasticsearch_cpu_percent", es_cpu, "gauge", "Elasticsearch node OS CPU usage percent")
        add("elk_elasticsearch_jvm_heap_percent", es_heap, "gauge", "Elasticsearch JVM heap used percent")
        add("elk_elasticsearch_disk_used_percent", disk_used_pct, "gauge", "Elasticsearch filesystem disk used percent")
        add("elk_elasticsearch_disk_available_bytes", disk_avail, "gauge", "Elasticsearch filesystem available bytes")
        add("elk_elasticsearch_indexing_rejections_total", write_rejected, "counter", "Total Elasticsearch write thread_pool indexing rejections")
        add("elk_elasticsearch_app_logs_total", app_cnt, "gauge", "Total indexed documents in app-logs-*")
        add("elk_elasticsearch_dlq_docs_total", dlq_cnt, "gauge", "Total quarantined documents in logs-dlq-*")

        # Service Log-Query Metrics over Sliding Window (Step 11)
        svc_query = {
            "size": 0,
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"process_tag": "Performance.Metric.StatisticsPartial"}},
                        {"range": {"@timestamp": {"gte": f"now-{LOOKBACK_MINUTES}m", "lte": "now"}}},
                    ]
                }
            },
            "aggs": {
                "max_sys_cpu": {"max": {"field": "details.cpuSysTotal"}},
                "max_priv_mem": {"max": {"field": "details.memoryProcPrivate"}},
                "min_free_threads": {"min": {"field": "details.threadFreeWorker"}},
                "sum_fails": {"sum": {"field": "details.fail"}},
            },
        }
        svc_res = http_json(f"{ES_URL}/app-logs-*/_search", method="POST", auth=True, payload=svc_query)
        recent_hits = int(svc_res.get("hits", {}).get("total", {}).get("value", 0))
        aggs = svc_res.get("aggregations", {})

        add("elk_service_recent_logs_count", recent_hits, "gauge", f"Metric logs count in last {LOOKBACK_MINUTES}m")

        if recent_hits > 0:
            max_cpu = aggs.get("max_sys_cpu", {}).get("value")
            max_mem = aggs.get("max_priv_mem", {}).get("value")
            min_thr = aggs.get("min_free_threads", {}).get("value")
            sum_fail = aggs.get("sum_fails", {}).get("value") or 0

            if max_cpu is not None:
                add("elk_service_max_system_cpu_percent", round(float(max_cpu), 2), "gauge", f"Max details.cpuSysTotal in last {LOOKBACK_MINUTES}m")
            if max_mem is not None:
                add("elk_service_max_private_memory_bytes", int(max_mem), "gauge", f"Max details.memoryProcPrivate bytes in last {LOOKBACK_MINUTES}m")
            if min_thr is not None:
                add("elk_service_min_free_worker_threads", int(min_thr), "gauge", f"Min details.threadFreeWorker in last {LOOKBACK_MINUTES}m")
            add("elk_service_fail_events_window", int(sum_fail), "gauge", f"Sum of details.fail in last {LOOKBACK_MINUTES}m")
        else:
            add("elk_service_fail_events_window", 0, "gauge", f"Sum of details.fail in last {LOOKBACK_MINUTES}m")

        dlq_win_query = {"query": {"range": {"@timestamp": {"gte": f"now-{LOOKBACK_MINUTES}m", "lte": "now"}}}}
        dlq_win = int(http_json(f"{ES_URL}/logs-dlq-*/_count", method="POST", auth=True, payload=dlq_win_query).get("count", 0))
        add("elk_service_dlq_errors_window", dlq_win, "gauge", f"Quarantined DLQ records in last {LOOKBACK_MINUTES}m")

    except Exception:
        add("elk_elasticsearch_up", 0, "gauge", "1 if Elasticsearch API is reachable, 0 otherwise")

    # 3. Logstash Pipeline Metrics (Step 18)
    try:
        ls = http_json(f"{LOGSTASH_URL}/_node/stats/pipelines,jvm", auth=False, timeout=4)
        ls_heap = float(ls.get("jvm", {}).get("mem", {}).get("heap_used_percent", 0))
        main_pipe = ls.get("pipelines", {}).get("main", {})
        events = main_pipe.get("events", {})
        queue_cap = main_pipe.get("queue", {}).get("capacity", {})
        pq_size = int(queue_cap.get("queue_size_in_bytes", 0))
        pq_max = int(queue_cap.get("max_queue_size_in_bytes", 0))
        pq_pct = round((pq_size / pq_max) * 100.0, 2) if pq_max > 0 else 0.0

        dlq_out = 0
        for inp in main_pipe.get("plugins", {}).get("inputs", []):
            if inp.get("name") == "dead_letter_queue":
                dlq_out = int(inp.get("events", {}).get("out", 0))
                break

        add("elk_logstash_up", 1, "gauge", "1 if Logstash monitoring API (:9600) is reachable, 0 otherwise")
        add("elk_logstash_jvm_heap_percent", ls_heap, "gauge", "Logstash JVM heap used percent")
        add("elk_logstash_events_in_total", int(events.get("in", 0)), "counter", "Total events received by Logstash main pipeline")
        add("elk_logstash_events_filtered_total", int(events.get("filtered", 0)), "counter", "Total events filtered by Logstash main pipeline")
        add("elk_logstash_events_out_total", int(events.get("out", 0)), "counter", "Total events emitted by Logstash main pipeline")
        add("elk_logstash_pipeline_duration_ms_total", int(events.get("duration_in_millis", 0)), "counter", "Total pipeline processing duration in ms")
        add("elk_logstash_pq_size_bytes", pq_size, "gauge", "Current Logstash Persistent Queue size in bytes")
        add("elk_logstash_pq_max_bytes", pq_max, "gauge", "Max Logstash Persistent Queue capacity in bytes")
        add("elk_logstash_pq_used_percent", pq_pct, "gauge", "Logstash Persistent Queue utilization percent")
        add("elk_logstash_dlq_events_total", dlq_out, "counter", "Total events processed from Logstash internal DLQ")
    except Exception:
        add("elk_logstash_up", 0, "gauge", "1 if Logstash monitoring API (:9600) is reachable, 0 otherwise")

    return "\n".join(lines) + "\n"


class MetricsHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/metrics":
            body = build_metrics().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/healthz":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok\n")
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    print(f"Starting ELK Prometheus Exporter on :{LISTEN_PORT} (ES={ES_URL}, LS={LOGSTASH_URL})", flush=True)
    HTTPServer(("0.0.0.0", LISTEN_PORT), MetricsHandler).serve_forever()
