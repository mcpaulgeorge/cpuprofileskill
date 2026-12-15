# cpuprofileskill

Hardware-aware and evidence-based Claude Code Skill for SGLang Prefill/Decode (PD) thread attribution, NUMA-aware CPU affinity, and TPOT optimization on Linux, including Hygon CPUs, Mooncake/RDMA/RoCE, MXCCL/NCCL and IRQ interference.

## Install

Clone this repository, then install the skill into your Claude Code project:

```bash
git clone https://github.com/mcpaulgeorge/cpuprofileskill.git
mkdir -p .claude/skills/sglang-pd-affinity
cp -a cpuprofileskill/SKILL.md cpuprofileskill/scripts cpuprofileskill/references .claude/skills/sglang-pd-affinity/
```

Or install globally:

```bash
git clone https://github.com/mcpaulgeorge/cpuprofileskill.git
mkdir -p ~/.claude/skills/sglang-pd-affinity
cp -a cpuprofileskill/SKILL.md cpuprofileskill/scripts cpuprofileskill/references ~/.claude/skills/sglang-pd-affinity/
```

Open a new Claude Code session and invoke `/sglang-pd-affinity stage=0`. Review each stage before continuing with `stage=1` through `stage=5`. `stage=all` only plans the sequence and performs stage 0.

## Stages

| Stage | Purpose |
|---|---|
| 0 | Inspect hardware and NUMA, CPU/GPU/NIC topology |
| 1 | Discover P/D processes and PID namespaces |
| 2 | Attribute same-name threads using multiple evidence sources |
| 3 | Diagnose scheduler, communication, IRQ and CPU contention |
| 4 | Draft an affinity plan and rollback procedure; approval before changes |
| 5 | Validate TPOT/ITL and throughput via controlled A/B experiments |

## Files

- `SKILL.md`: supervised workflow, evidence requirements and safety gates.
- `scripts/pd_inspect.py`: read-only Linux hardware/process/thread/IRQ collector (Python stdlib only).
- `references/thread-attribution.md`: thread identity confidence and profiling guidelines.
- `references/affinity-experiments.md`: NUMA placement and A/B validation rules.
- `tests/test_collector.py`: collector smoke tests.

## Check

```bash
python3 -m unittest discover -s tests -v
python3 scripts/pd_inspect.py hardware --out /tmp/sglang-hardware.json
```

**Status:** Experimental. This skill is not vendor-certified and has not been validated on a production Hygon server. Diagnostics are read-only by default; profiling attaches and affinity/IRQ modifications require user approval.
