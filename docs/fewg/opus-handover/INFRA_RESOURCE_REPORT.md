# FEWG Infrastructure Resource Report

Evidence date: 2026-12-05 19:19–19:25 IST. Scope: read-only checks on
`fewg.publicvm.com`. Values below are measured unless marked
projected.

## Measured VM capacity

| Resource | Measured value | Evidence |
| --- | --- | --- |
| CPU | 6 vCPU visible | `nproc=6`; Intel Xeon Platinum 8269CY @ 2.50GHz |
| RAM total | 15 GiB | `free -h`: Mem 15Gi |
| RAM used | 2.5 GiB | `free -h`: used 2.5Gi |
| RAM available | 13 GiB | `free -h`: available 13Gi |
| Swap | 0 B total / 0 B used | `free -h` |
| Disk total | 146 GiB | `df -h /`: `/dev/vda2` 146G |
| Disk used | 28 GiB (21%) | `df -h /`: 28G used, 111G available |
| Load | 0.43 / 0.53 / 0.49 at inventory | `uptime` during inventory |

## Docker storage

| Item | Measured value | Evidence |
| --- | --- | --- |
| Images | 15 total, 4 active, 26.15 GB, 20.61 GB reclaimable | `docker system df` |
| Containers | 4 active, 90.11 kB writable layer total | `docker system df` |
| Local volumes | 5 total/active, 193.6 MB | `docker system df` |
| Build cache | 0 B | `docker system df` |
| FEWG backups | 729 MB total | `du -sh /opt/fewg/claw3d/backups` |
| Pre-deploy backups | 7 tarballs, about 104–105 MB each, plus small `.env.tgz` files | `ls -lh /opt/fewg/claw3d/backups` |

Reclaimable image space is old image layers. Do not prune casually:
rollback depends on retaining previous SHA images or being able to
pull them again from GHCR with Actions authentication.

## Container consumption snapshot

Snapshot during verification activity; OpenClaw CPU is bursty during
agent/CLI work and should not be read as idle load.

| Container | Limit | Snapshot CPU | Snapshot memory | Network I/O | Block I/O |
| --- | --- | --- | --- | --- | --- |
| `fewg-claw3d` | 1 GiB / 1.0 CPU | 16.00% | 98.39 MiB / 1 GiB | 9.35 MB / 24.4 MB | 344 kB / 3.58 MB |
| `fewg-openclaw` | 2 GiB / 1.5 CPU | 149–153% | 1.295–1.679 GiB / 2 GiB | 734 kB / 1.81 MB | 520 MB / 3.07 MB |
| `fewg-reverse-proxy` | 256 MiB / 0.5 CPU | 0.22% | 28.33 MiB / 256 MiB | 129 MB / 141 MB | 5.66 MB / 12.3 kB |
| `fewg-oauth2-proxy` | 128 MiB / 0.25 CPU | 0.33% | 15.04 MiB / 128 MiB | 23 MB / 7.57 MB | 6.62 MB / 0 B |

Current configured limits total about 3.375 GiB RAM and 3.25 CPU.
Measured container memory across snapshots is about 1.44–1.82 GiB
total. OpenClaw is the bursty service: one snapshot showed 1.679 GiB
(83.94% of its 2 GiB limit) and CPU at its 1.5 CPU cap during active
work. Treat CPU admission control as required before adding several
departments.

## Strike Pickers capacity assessment

Proposed Strike Pickers containers:

| Service | RAM limit | CPU limit |
| --- | ---: | ---: |
| Market-data container | 512 MiB | 0.5 CPU |
| Strike-engine container | 1 GiB | 1.0 CPU |
| Total addition | 1.5 GiB | 1.5 CPU |

Assessment: **fits on the current VM** if the services are
deterministic workers and do not add another LLM gateway. After the
addition, configured limits would be about 4.875 GiB RAM and 4.75
CPU on a 15 GiB / 6 vCPU VM, leaving headroom for the host, GitHub
runner, deploys, and OpenClaw bursts. RAM is not the constraint;
CPU burst contention with OpenClaw and backtesting is the constraint.

Projected future capacity, assuming shared platform services and
lightweight deterministic department workers:

| Department shape | Projected envelope | Notes |
| --- | --- | --- |
| Market-data only | 256–512 MiB / 0.25–0.5 CPU | One shared Dhan service should serve all departments |
| Deterministic engine | 512 MiB–1 GiB / 0.5–1 CPU | SQLite/Parquet on volume; no LLM in loop |
| Agent-heavy department | OpenClaw turn bursts + worker envelope | Model inference is external, but gateway/tool CPU is local |
| Backtesting batch | 1–2 CPU bursts, disk-heavy | Run as scheduled batch with concurrency limits |

Planning estimate: Strike Pickers plus roughly 3–5 additional light
departments can fit if they share the market-data service, model
gateway, observability, backup, and CI/CD. Heavy backtesting or
multiple always-on streaming consumers should trigger a separate
resource review before adding infrastructure.

## Thresholds and alerting

Use existing lightweight checks first: FEWG monitor timer,
`verify_platform.sh`, Docker health, `docker stats`, `df -h`,
`free -m`, OpenClaw usage/cost views, and smoke tests.

| Signal | Warning | Critical | Action |
| --- | ---: | ---: | --- |
| Root disk used | 70% | 85% | Existing monitor prunes Docker images at ≥85%; add 70% early warning and protect rollback images |
| Docker reclaimable images | >10 GB | >20 GB | Measured 20.61 GB reclaimable; keep current + previous Claw3D SHA images |
| Available RAM | < 3 GiB sustained | < 1.5 GiB or swap growth | Reduce worker concurrency; inspect OpenClaw/worker memory |
| CPU load | > 4.5 for 15 min | > 6 for 15 min | Pause batch/backtests; inspect runaway agent/tool loops |
| Container restarts | any increase | repeated increases in 1h | Check logs, health, recent deploy |
| OpenClaw memory | >75% of limit for 15m | >90% or OOM/restart | Reduce concurrent turns; inspect session/tool payloads |
| Backup age | >36h | >72h or missing pre-deploy backup | Check backup timer/service |
| Data freshness | heartbeat age >60s in market hours | >5m or reconnect loop | Market-data service should expose last-tick age |

Do not install Prometheus/Grafana/Elasticsearch for this scale
unless a measured observability gap justifies the resource cost.
