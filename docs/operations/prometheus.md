# Prometheus Integration – Crownland Voice Stack

This guide hardens the `/metrics` endpoint, shows how to wire the scrape in production, and lists baseline alerts for latency and error spikes.

## 1. Endpoint Hardening
- Set `PROMETHEUS_METRICS_TOKEN` in `config/.env` (or the secret store consumed by systemd). Use a long random value, e.g. `openssl rand -hex 32`.
- Optional: for local development only, set `PROMETHEUS_METRICS_ALLOW_UNAUTH=true` to expose `/metrics` without authentication. Leave it unset/`false` in every shared environment.
- Deploy the updated config and restart the ASGI worker:
  ```bash
  sudo systemctl restart crownland@thevoice.service
  sudo systemctl restart crownland@polaris.service    # if applicable
  ```
- Validate locally:
  ```bash
  curl -H "Authorization: Bearer ${PROMETHEUS_METRICS_TOKEN}" http://127.0.0.1:8002/metrics
  ```

## 2. Scrape Configuration
Example stanza for `prometheus.yml` (Linux host scrape via HTTPS with a bearer token file):

```yaml
scrape_configs:
  - job_name: crownland_voice
    metrics_path: /metrics
    scheme: https
    static_configs:
      - targets:
          - voice-prod.crownland.ai   # Gunicorn/ASGI reverse proxy host
    bearer_token_file: /etc/prometheus/secrets/crownland_voice_metrics.token
    tls_config:
      insecure_skip_verify: false
    scrape_interval: 15s
    scrape_timeout: 10s
```

Prepare the bearer token file with `chmod 600` and keep it synchronized with the value in `PROMETHEUS_METRICS_TOKEN`. For multi-instance deployments, duplicate the job with an adapted `job_name` and `targets`.

## 3. Baseline Alert Rules
Place the following snippet in your Prometheus rule files (e.g. `/etc/prometheus/rules/crownland_voice_alerts.yml`) and load it via `rule_files`:

```yaml
groups:
  - name: crownland_voice_latency
    rules:
      - alert: CrownlandVoiceHighASRLatencyP95
        expr: histogram_quantile(0.95, sum(rate(crownland_asr_latency_seconds_bucket[5m])) by (le)) > 1.2
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "Crownland Voice ASR latency P95 above 1.2s"
          description: "ASR wall-clock latency P95 stayed above 1.2 seconds for the last 5 minutes."
      - alert: CrownlandVoiceRAGLatencyHigh
        expr: max_over_time(crownland_rag_latency_seconds[5m]) > 0.6
        for: 10m
        labels:
          severity: warning
        annotations:
          summary: "Crownland Voice RAG latency above 600ms"
          description: "Retrieval gauge exceeded 0.6 seconds for at least 10 minutes (check vectorstore/FAISS health)."
  - name: crownland_voice_errors
    rules:
      - alert: CrownlandVoiceASRErrorsSpike
        expr: sum(rate(crownland_asr_errors_total[5m])) by (backend) > 5
        for: 5m
        labels:
          severity: critical
        annotations:
          summary: "ASR errors spiking on backend {{ $labels.backend }}"
          description: "Error rate exceeded 5/min on backend {{ $labels.backend }} (model {{ $labels.model | default \"unknown\" }})."
```

Tune thresholds as the production baselines stabilise. Pair these alerts mit den JSONL-Latenzfeldern aus `scripts/ops/log_session.py` (`latency_status`, `latency_breaches`, `total_latency_ms`) to confirm, dass der GPT-4o-Rollback die First-Token-/Gesamt-Latenz unter 1.2 s bzw. 1.6 s hält.

## 4. Maintenance Checklist
- Rotate `PROMETHEUS_METRICS_TOKEN` alongside other service secrets; update the Prometheus token file at the same time.
- Document Prometheus scrape endpoints in the deployment inventory and limit network access to the monitoring subnet.
- Keep `prometheus-client` pinned in `requirements.txt` so metric names remain stable. Re-run smoke checks after library upgrades.
