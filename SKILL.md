---
name: sglang-pd-affinity
description: >-
  Diagnose and optimize SGLang disaggregated prefill/decode (PD) CPU thread placement
  on Linux, including Hygon CPUs, NUMA, Mooncake/RDMA/RoCE, MXCCL/NCCL, IRQ and TPOT.
  Use for same-name threads, unknown SGLang thread identities, taskset/affinity, CPU
  interference, scheduler stalls, Linux perf, container P/D profiling and A/B validation.
  Discovery and reporting are read-only; never change live affinity without approval.
argument-hint: "stage=0|1|2|3|4|5|all [pid=1234] [role=decode]"
disable-model-invocation: true
user-invocable: true
---

# SGLang PD Thread Attribution & NUMA-Aware Affinity

This is a supervised, evidence-first diagnostic workflow. Follow the **stage gate** after every phase; `stage=all` means *generate the plan for all stages*, not execute writes/benchmarks without review. Use the bundled stdlib-only collector `scripts/pd_inspect.py`; supplementary reference `references/thread-attribution.md` and `references/affinity-experiments.md`.

## Core safety contract

- Default = **read-only**. Never restart SGLang, change process/IRQ affinities, disable irqbalance, change sysctls, kernel IRQ steering, cgroups, environment or Docker without explicit approval per proposed change.
- Avoid `sudo` until the user explicitly approves a named read-only command; never use blanket sudo. Do not attempt to bypass ptrace/perf restrictions. `perf`, `strace`, `py-spy`, `gdb` may pause or slow production; obtain approval even for bounded sampling. Do not attach a debugger by default.
- Never infer thread role from `top -H` row number, TID ordering, repeated `comm` names, current CPU, or high CPU% alone. Distinguish process role (Prefill/Decode/Router) from intra-process thread role (Scheduler, KV transfer worker, collective comm, frontend, Python pools, unknown).
- TID is ephemeral. Always record **host PID + host TID + task start_ticks + process start/host identity + sample time** before applying an affinity change. Stop if identity changes.
- Container `/proc` can show a different PID namespace. Run host collection for host PIDs, compare `NSpid`, cgroup and container metadata. A PID only is insufficient evidence across namespace boundaries.
- Always respect `Cpus_allowed_list`, effective cpuset, online CPUs, and cpuset exclusivity; never assume NUMA node numbering corresponds to GPUs 1:1. `numa_node=-1` means unknown, not node 0.
- No invented improvements. A/B runs must use identical load and report p50/p95/p99 TPOT/ITL plus throughput and variance; source/method/units required.
- Place all outputs under `./pd_affinity_reports/<UTC timestamp>/`, excluding sensitive environment contents and credentials. Never auto-upload reports. Capture only needed command flags; avoid logging access tokens.

## Stage navigation

Each stage performs only its own operations, writes `<stage>-report.md` plus JSON/CSV evidence, and then **stops**. When an upstream report is missing, execute only the minimum required prior *read-only* stage(s), then stop. Begin every stage with a brief plan and end with **evidence / findings / unknowns / next stage / exact commands awaiting approval**.

| Stage | Goal | Artifacts | Gate to continue |
|---|---|---|---|
| 0: preflight | hardware and topology | 00-hardware.json, 00-report.md | Node/CPU/NIC/GPU map verified |
| 1: discovery | identify P/D processes + containers | 01-processes.json, 01-report.md | host PIDs and roles independently confirmed |
| 2: attribution | identify threads despite same names | 02-threads.json, 02-thread-map.csv, 02-report.md | confidence and unresolved IDs reported |
| 3: diagnosis | find scheduling and network interference | 03-report.md, bounded samples | metrics tied to workload and thread evidence |
| 4: policy | generate proposed core assignments | 04-plan.md, 04-apply.sh, 04-rollback.sh | **user approval before apply** |
| 5: experiment | compare baseline/candidate and revert | 05-results.md, raw benchmark results | candidate accepted only on real evidence |

`stage=all`: print the full plan, begin at Stage 0, and pause after it; do not autonomously progress past gates.

## Stage 0 — environment inventory (read-only)

Run collector from this skill directory (never assume the working directory is skill directory):

```bash
python3 scripts/pd_inspect.py hardware --out pd_affinity_reports/RUN/00-hardware.json
```

Use a unique `RUN` directory for this invocation. Interpret OS, kernel, vendor (Hygon or otherwise), cores/sockets/SMT, online/isolated CPUs, `lscpu -e`, sysfs NUMA `cpulist` and distances, effective cgroups/cpusets, all PCI GPUs and RDMA-capable network devices and their NUMA node. Check NIC interfaces and driver, optionally `ibv_devinfo`, `rdma link`, `ethtool -i IFACE`, `lspci -nn` if available/readable; check `nvidia-smi topo -m` only if installed. Distinguish PCI node from physical NUMA locality; `numa_node=-1` or missing locality remains unverified. Check IRQ visibility and permissions. For containers check container cpusets separately. Do not assume the user-described four GPU NUMA nodes are factual until measured. Produce a topology table, physical-core sibling map, allowed CPUs, potential IRQ conflicts, and blockers. Stop.

## Stage 1 — process discovery (read-only)

```bash
python3 scripts/pd_inspect.py processes --out pd_affinity_reports/RUN/01-processes.json
```

Build PPID process tree and recognize command flags `--disaggregation-mode prefill|decode` where present. Cross-check process command line, SGLang master/frontend/TP worker descendants, container process namespaces (`NSpid` and cgroup), listening ports (`ss -lntp` where permitted), and model/server info only if local endpoints are authorized. A `sglang` worker without role flag is `unknown` until linked to a confidently identified launch hierarchy or application source/log evidence. Do not assume every `python` or every child of a router is a worker. Inspect source revision if available (`python -c 'import sglang; ...'` inside a known environment) and Mooncake/collective library versions. Separate P and D process trees, GPU ranks, model and service ports. Stop.

## Stage 2 — THREAD IDENTIFICATION (primary value)

Before sampling, read `references/thread-attribution.md`. For all verified P/D host PIDs (or user-specified PID):

```bash
python3 scripts/pd_inspect.py threads --pids PID1 PID2 --seconds 3 --out pd_affinity_reports/RUN/02-threads.json --csv pd_affinity_reports/RUN/02-thread-map.csv
```

Record host PID/TID/start_ticks, `comm`, state, `wchan`, CPU runtime delta, runqueue wait delta, ctx-switch delta, last CPU, allowed mask. Derive CPU% per one CPU. Read-only snapshots do **not** expose a perfect thread identity. Enhance in evidence ladder order:

1. Static process tree, cmdlines, launch flags, source code and symbol map in installed SGLang and Mooncake/communication libraries. Check actual version because roles/names change.
2. Repeated 2–3 timed snapshots *under an identified request load*, compare CPU bursts, wait sites, migrations, and thread lifetimes across P and D. Calculate baseline vs active deltas, not only instantaneous utilization.
3. If permitted, bounded `ps -L -p PID -o pid,tid,comm,stat,psr,pcpu,wchan:32` and `/proc/PID/task/TID/stack` (when supported). Kernel stack / wchan do not identify userspace function names.
4. After explicit approval, use `perf record -g --tid TID -- sleep N` where supported (test `perf list`, restrictions); or bounded `strace -f -ttT`/`py-spy`/`gdb` with stated pause/overhead risk. Prefer non-stopping profilers first. Respect runtime/ptrace constraints; report unavailable evidence instead of guessing.
5. Cross-check symbol stacks, Python traceback/call locations where legitimately obtainable, relevant SGLang source (`scheduler.py`, workers, disaggregation transfer components) and Mooncake runtime frames. Correlate with workload phases, not labels alone.

Classify each thread into `Scheduler/control`, `KV transfer/Mooncake`, `GPU collective/MXCCL/NCCL`, `frontend/router`, `tokenizer/detokenizer`, `Python runtime/pool`, `other I/O`, or `unknown`. A sleeping thread in `futex_wait` is **not** automatically a transfer thread; a high-CPU thread is **not** automatically Scheduler. Use `confirmed` for source/symbol evidence plus phase correlation, `probable` for at least two independent behavioral signals, `unknown` otherwise. Output `02-thread-map.csv` with columns: `host_pid,host_tid,start_ticks,nspid,comm,same_name_count,thread_class,confidence,evidence,cpu_pct,runqueue_wait_ms,last_cpu,allowed_cpus,notes` (add role and NUMA columns after confirming topology). Do not force unknown into class. Stop.

## Stage 3 — bottleneck attribution

Read `references/thread-attribution.md` and compare baseline vs active samples. Focus on D-side scheduler ready-to-run delays (runqueue), time in user/kernel, off-NUMA wakeups and migrations, Mooncake transfer worker contention, comm-thread busy-polling, softirq/IRQ and NIC queue CPU placement, SMT sibling contention. Capture `/proc/interrupts` counter deltas (`python3 scripts/pd_inspect.py irq --seconds 3 --out pd_affinity_reports/RUN/03-irq.json`), check `/proc/irq/*/smp_affinity_list` for NIC-related IRQs, `cat /proc/softirqs`, `mpstat -P ALL`/`pidstat -t` if installed. Avoid interpreting arbitrary IRQ rows as RoCE without matching NIC PCI/driver/MSI queue identity. Use `perf sched` only when permitted and supported. Correlate decode TPOT/ITL spikes to the same timeframe; do not equate a correlation to causality. Enumerate competing mechanisms (GPU wait, transfer wait, queue latency, NIC congestion) and differentiate CPU affinity from network or GPU bottlenecks. Optional benchmark methodology: installed SGLang `sglang.bench_serving` (verify flags via `--help`) with fixed dataset, prompts, output length, concurrency, seeds when supported and identical request routing. Stop.

## Stage 4 — propose placements; do not apply

Read `references/affinity-experiments.md`. Generate candidate groups from topology: separate physical cores for latency-critical D scheduler/control threads, avoid their SMT siblings for IRQ/RDMA busy-poll if possible, place NIC IRQ/transfer workers near effective NIC NUMA with enough capacity, place GPU-related comm threads considering GPU NUMA and workload, preserve unused service/OS cores. Respect permitted cpusets (host AND container). Avoid hardcoded `first 8 cores`, equal `4+4` split, or `one NUMA = one GPU` assumptions. Prefer minimal intervention: (A) pin 1–2 *confirmed* D latency-critical TIDs, (B) isolate verified transfer threads, (C) consider IRQ changes only with separately documented approval. Offer capacity/oversubscription table, topology rationale, expected risk and measurable TPOT hypothesis. Build scripts with shell `set -euo pipefail`, TID starttime recheck, current masks snapshot, valid CPU-list intersection, explicit user-confirmed changes; never auto-run. Differentiate host `taskset -pc TID` from process-wide affinity: `taskset -apc PID` affects all threads and is **not** the default. For IRQ, write a separate optional proposal instead of including in default apply script. Stop and request approval.

## Stage 5 — controlled A/B evaluation

Only after explicit approval, verify service health, save a fresh TID map and affinity snapshot, run matched baseline experiments multiple times, apply approved *minimum* candidate, verify actual affinity (`taskset -pc TID` and `/proc`), run matched candidate experiments, report p50/p95/p99 TPOT/ITL, throughput, TTFT, runqueue delay, CPU migrations, IRQ dispersion and CPU utilization. Restore every changed mask after measurement or on failure/interruption, using recorded original values; report unreverted changes and never call rollback successful without verifying. Re-run baseline (A/B/A) if possible to estimate drift. Do not report a real-world improvement without actual benchmark files. Stop.

## Reporting principles

For each claim cite an artifact path, exact relevant lines/fields or command and timestamp. Include a table of unknowns and permission failures. The goal is to *explain what each thread does* before any tuning. If profiling shows that all candidate threads remain indistinguishable, recommend targeted instrumentation/logging in a version-matched SGLang/Mooncake build as a separate explicitly approved development task; do not manufacture identity. A native application thread naming patch can be suggested only with a tested and rollbackable build path.

## Source of workflow inspiration

Intel `linux-perf` preflight→profile→interpret; `performance-patterns` finding→specific remedy→verify; `sglang-xpu-bench` server verification→controlled metrics. This skill is a separate community-designed workflow for Hygon and heterogeneous platforms, *not* a copy or Intel-validated performance claim. Also consult current SGLang PD documentation and installed source/version rather than treating online defaults as guarantees.
