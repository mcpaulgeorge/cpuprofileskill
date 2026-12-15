# Affinity decision and validation guide

## Placement priorities

Never apply hardcoded physical core ranges. Derive physical CPUs from `(socket,core)` tuples in `lscpu -e`; SMT siblings have the same socket+core and must be treated as one physical-core resource for latency interference. A NUMA node can span/contain GPU/NIC locality non-uniformly. PCI NUMA nodes may be `-1` and NIC/RDMA devices may be on a different IOMMU/PCI hierarchy than assumed. Verify RDMA netdev association using sysfs/`rdma link`/driver before mapping IRQ.

1. Build available CPUs = online ∩ process Cpus_allowed_list ∩ container effective cpuset ∩ approved cores (if any). Reserve shared service/OS CPUs and respect other tenants.
2. Identify D Scheduler/control class with `confirmed` confidence; propose 1+ dedicated physical core(s) for the hot latency-critical TIDs, only if measured runnable wait supports it.
3. Identify Mooncake/RDMA worker TIDs and NIC IRQ/MSI-X queues; place in nearby NUMA physical cores **different from D scheduler cores** when resources allow. NIC IRQ steering often controlled by irqbalance; don't assume manual masks persist.
4. Identify MXCCL/NCCL threads: only isolate if stack and contention show they matter. Busy-polling may take a whole CPU and still be low critical-path impact.
5. Consider P and D co-location only under host topology/load constraints; if on separate devices/process groups, tune only the verified D critical path initially.
6. If no free physical cores exist, report contention and conservative alternatives; do not overcommit on logical CPU counts.

## Safe manual templates (DO NOT EXECUTE automatically)

Read individual thread affinity:

```bash
taskset -pc "$TID"
```

One-TID change (requires fresh identity + explicit approval):

```bash
taskset -pc 8-9 "$TID"       # REPLACE 8-9 with verified allowed CPUs
```

Careful: `taskset -pc <TID>` is per-thread; `taskset -apc <PID>` changes every thread in a process. The latter may starve RDMA and collective threads and is not a valid substitute.

### IRQ optional change

Only after NIC MSI-X IRQ mapping to a specific RDMA queue and explicit permission; save current mask, document irqbalance behavior and cgroup impact, apply and verify one IRQ at a time, then restore. A `/proc/interrupts` line matching a generic Ethernet label is not adequate proof of an RDMA IRQ.

## Benchmark rigor

- Record SGLang version and exact launch args, transfer backend, P/D routing, model, TP/PP/DP, GPU clocks/memory, node CPU load, request mix and concurrency.
- Keep requests identical (input/output lengths, seed if possible, tokenizer and stop conditions). Warm both conditions comparably.
- Compare at least 3 runs A vs 3 runs B (if service budget permits), plus A rollback, and report median/between-run variation. Use p50/p95/p99 TPOT and token ITL when raw per-request/per-token data is available; if a built-in metric reports only average TPOT, do **not** relabel it as p95 TPOT.
- Primary go/no-go: consistent TPOT tail reduction without material regression in request throughput/TTFT. Include runtime runqueue and migration changes to verify mechanism.
- Always verify rollback in live `/proc` after the change, not merely execute a rollback command.
