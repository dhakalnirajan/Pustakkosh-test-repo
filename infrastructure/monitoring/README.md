# Monitoring integration plan

The current API does not expose a Prometheus metrics endpoint, and the GPU inference server is an ML-owner-provided module. This folder therefore documents the integration points instead of shipping a misleading scrape configuration that would return empty metrics.

Recommended cluster stack:

- Prometheus Operator or managed Prometheus for scraping and alerting.
- Grafana dashboards for API, PostgreSQL, node/pod resource, and inference health.
- NVIDIA DCGM Exporter on GPU nodes for utilization, memory, power, temperature, and ECC telemetry.
- kube-state-metrics and node-exporter for cluster scheduling and host-level signals.
- OpenTelemetry instrumentation in the FastAPI application and model server before adding distributed traces.

Minimum alerts to configure:

- API 5xx rate, p95/p99 latency, pod restart loops, readiness failures, and CPU/memory saturation.
- PostgreSQL connection saturation, storage pressure, replication lag (if applicable), failed backups, and restore-test age.
- GPU allocation failures, GPU memory exhaustion, sustained utilization anomalies, inference p95 latency, model-server restarts, and stale model artifact version.
- Training job failure, deadline exceeded, repeated OOM, and incomplete artifact publication.

Do not use CPU utilization as a proxy for GPU saturation. GPU-aware autoscaling requires DCGM metrics exported through a custom-metrics adapter and should be introduced only after queue/latency behavior has been measured.
