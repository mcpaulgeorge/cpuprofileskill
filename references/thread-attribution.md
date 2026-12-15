# Thread attribution playbook

## Evidence ladder

`comm` is at most 15 visible bytes and commonly reused by thread pools. Process/Python scheduler loops, Mooncake C++ workers, MXCCL/NCCL collective engines, PyTorch interop/OpenMP pools, network poller threads, and IRQ kernel threads may use identical or generic names. `top -H` order has no semantic meaning. An IRQ thread may not belong to the SGLang PID at all.

1. Bind outer identity: host PID, PPID, namespace `NSpid`, role-defining launch flags, container cgroup, TP worker parentage; record task `stat` field 22 (`starttime`) to avoid TID reuse.
2. Per-TID inspect `schedstat` CPU running ns and runqueue waiting ns over bounded periods; note availability can depend on kernel `CONFIG_SCHEDSTATS`. `schedstat` is not always comparable across kernels; absence/zeros mean unknown, not no wait.
3. Under idle vs loaded requests identify activity signatures: request bursts scheduler, prefill-to-decode transfer waves, GPU collective launches, user frontend events. These patterns are **hypotheses** until source frames and time correlation support them.
4. `wchan` kernel wait site is weaker evidence; `futex` merely means waiting on a synchronization object. Python and CUDA runtimes may expose generic stacks.
5. Escalate with approval to `perf record -g -t TID -- sleep 5` or `perf sched record` (if supported), carefully bounded `strace -f -p PID -e ...` (may add significant slowdown), `py-spy` for Python frames (ptrace restriction), or manually reviewed GDB thread backtrace. Reconcile native symbols to source/build IDs. Kernel stack cannot substitute for user stack.
6. Build classification from ≥2 independent signals. Confidence `confirmed` requires version-matched source/function evidence AND workload-timing correspondence. `probable` requires ≥2 independent signals. Otherwise `unknown`.

## Suggested class boundaries

- `Scheduler/control`: model dispatch and decode scheduling loops. Not the same as process leader or first TID.
- `KV transfer/Mooncake`: RDMA KV transfer management or polling; distinguish C++ transfer worker from SGLang scheduling thread waiting for transfer completion.
- `GPU collective/MXCCL/NCCL`: collective communication or async proxy workers. CPU activity alone does not show impact on TPOT. Underlying runtime may create non-obvious threads.
- `frontend/router`: HTTP, tokenizer, request routing. Router can be a separate PID.
- `tokenizer/detokenizer`: token encode/decode workers.
- `Python runtime/pool`: thread pools, OpenMP/BLAS, runtime helpers.
- `other I/O`: logs, monitors, socket handling.
- `unknown`: neither role nor mechanism proven.

## Observational sample

- 3 seconds idle, 3 seconds active and optionally 3 seconds high concurrency, with identical PID/TID/starttime identity validation.
- Analyze delta runtime, runqueue waiting, context switches and last CPU. `last_cpu` is an observation, **not** an affinity mask or evidence of NUMA locality by itself.
- When work is inside a container, host sees host TIDs. Provide `/proc/TID/status` NSpid where available; never pass container-visible TIDs to host taskset without translation.
- `perf_event_paranoid` and capabilities can prevent stacks; this is an unknown, not license to silently elevate privileges.

## Symptoms and likely next investigation

| Signal | Candidate explanation | Disambiguation |
|---|---|---|
| high scheduler runqueue wait | CPU contention / load balancing | per-TID migrations, competing tasks per core, affinity and cpuset |
| high KV worker CPU and NIC IRQ on scheduler CPU | poller/IRQ interference | align IRQ MSI-X queue to NIC driver/interface, activity timing, A/B isolation |
| sched thread mostly asleep | GPU/event/transfer waits rather than CPU starvation | call stacks, CUDA events, GPU timeline, Mooncake transfer metrics |
| all threads share `python`/`sglang` comm | naming/observability gap | user/native stacks and version-matched source; possibly add explicit naming in controlled build |
