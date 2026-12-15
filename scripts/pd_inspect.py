#!/usr/bin/env python3
"""Read-only SGLang PD hardware/process/thread discovery, stdlib only."""
import argparse, csv, datetime, json, os, pathlib, re, shutil, subprocess, sys, time
from collections import defaultdict

P = pathlib.Path

def read(path, limit=32768):
    try: return P(path).read_text(errors='replace')[:limit].strip()
    except (OSError, ValueError): return ''

def run(args, timeout=4):
    if not shutil.which(args[0]): return {'available': False}
    try:
        x=subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout, errors='replace')
        return {'available': True,'returncode':x.returncode,'stdout':x.stdout[:18000],'stderr':x.stderr[:500]}
    except (OSError,subprocess.TimeoutExpired) as e: return {'available':True,'error':str(e)}

def parse_status(txt):
    fields={}
    for line in txt.splitlines():
        if ':' in line:
            k,v=line.split(':',1); fields[k]=v.strip()
    return fields

def cpu_list(s):
    v=set()
    for part in s.strip().split(','):
        part=part.strip()
        if not part: continue
        try:
            if '-' in part:
                a,b=map(int,part.split('-',1)); v.update(range(a,b+1))
            else: v.add(int(part))
        except ValueError: pass
    return sorted(v)

def process_info(pid):
    base=P('/proc')/str(pid)
    st=parse_status(read(base/'status'))
    if not st: return None
    raw=(base/'cmdline')
    try: cmd=raw.read_bytes().replace(b'\0',b' ').decode(errors='replace').strip()
    except OSError: cmd=''
    role='unknown'
    m=re.search(r'--disaggregation-mode(?:=|\s+)(prefill|decode)\b',cmd)
    if m: role=m.group(1)
    elif re.search(r'\bsglang_router\b|\bsgl-router\b|launch_router',cmd): role='router'
    elif re.search(r'\bsglang\b|launch_server|sglang\.srt',cmd,re.I): role='sglang-unassigned'
    cg=read(base/'cgroup',3000)
    container=re.search(r'(?:docker[-/]|cri-containerd[-/]|kubepods[^\n]*?)([0-9a-f]{12,64})',cg)
    return {'pid':pid,'ppid':int(st.get('PPid','0')),'comm':read(base/'comm'),'role_hint':role,
            'nspid':st.get('NSpid',''), 'start_ticks':proc_start(pid,pid),
            'cmdline':cmd[:1200],'cgroup':cg[:700], 'container_id_hint':container.group(1) if container else '',
            'allowed_cpus':st.get('Cpus_allowed_list',''), 'threads':int(st.get('Threads','0'))}

def proc_start(pid,tid):
    s=read(P('/proc')/str(pid)/'task'/str(tid)/'stat',3000)
    try:
        rest=s[s.rfind(')')+2:].split()
        return int(rest[19]) # field 22 starttime; field 3 is rest[0]
    except (ValueError,IndexError): return 0

def tids(pid):
    d=P('/proc')/str(pid)/'task'
    try:return sorted(int(x.name) for x in d.iterdir() if x.name.isdigit())
    except OSError:return []

def snapshot(pid):
    rows=[]
    for tid in tids(pid):
        b=P('/proc')/str(pid)/'task'/str(tid)
        st=parse_status(read(b/'status'))
        sched=read(b/'schedstat')
        try: cpu_runtime,runqueue,_=map(int,sched.split()[:3])
        except (ValueError,IndexError): cpu_runtime=runqueue=0
        rows.append({'pid':pid,'tid':tid,'start_ticks':proc_start(pid,tid),'comm':read(b/'comm'),
                     'nspid':st.get('NSpid',''),
                     'state':st.get('State',''), 'last_cpu':last_cpu(pid,tid),
                     'allowed_cpus':st.get('Cpus_allowed_list',''),
                     'wchan':read(b/'wchan'), 'sched_runtime_ns':cpu_runtime, 'runqueue_wait_ns':runqueue,
                     'voluntary_ctx':int(st.get('voluntary_ctxt_switches','0')),
                     'involuntary_ctx':int(st.get('nonvoluntary_ctxt_switches','0'))})
    return rows

def last_cpu(pid,tid):
    s=read(P('/proc')/str(pid)/'task'/str(tid)/'stat',4000)
    try:return int(s[s.rfind(')')+2:].split()[36]) # processor = field39, index36
    except (ValueError, IndexError): return -1

def hardware():
    out={}
    for name,args in [('lscpu',['lscpu','-e=CPU,NODE,SOCKET,CORE,ONLINE']),
                      ('numactl',['numactl','-H']),('nvidia_smi',['nvidia-smi','--query-gpu=index,pci.bus_id,name','--format=csv,noheader']),
                      ('ip_br_link',['ip','-br','link'])]:out[name]=run(args)
    out['cpu_online']=read('/sys/devices/system/cpu/online')
    out['cpu_isolated']=read('/sys/devices/system/cpu/isolated')
    out['cpu_nohz_full']=read('/sys/devices/system/cpu/nohz_full')
    out['cpu_allowed_current']=read('/proc/self/status').split('Cpus_allowed_list:')[-1].splitlines()[0].strip() if 'Cpus_allowed_list:' in read('/proc/self/status') else ''
    out['nodes']={}
    for node in sorted(P('/sys/devices/system/node').glob('node[0-9]*')):
        out['nodes'][node.name]={'cpulist':read(node/'cpulist'),'distance':read(node/'distance')}
    out['pci_devices']=[]
    for dev in sorted(P('/sys/bus/pci/devices').glob('*')):
        klass=read(dev/'class')
        if klass.startswith(('0x03','0x02')):
            out['pci_devices'].append({'bdf':dev.name,'class':klass,'vendor':read(dev/'vendor'),
                                      'device':read(dev/'device'),'numa_node':read(dev/'numa_node'),
                                      'local_cpulist':read(dev/'local_cpulist')})
    out['interfaces']=[]
    for dev in sorted(P('/sys/class/net').glob('*')):
        p=dev/'device'
        if not p.exists(): continue
        out['interfaces'].append({'name':dev.name,'pci':os.path.basename(os.path.realpath(p)),
                                  'numa_node':read(p/'numa_node'),'local_cpulist':read(p/'local_cpulist'),
                                  'operstate':read(dev/'operstate')})
    out['rdma_devices']=[]
    for dev in sorted(P('/sys/class/infiniband').glob('*')):
        out['rdma_devices'].append({'name':dev.name,'pci':os.path.basename(os.path.realpath(dev/'device')),
                                    'numa_node':read(dev/'device/numa_node')})
    out['cgroup_cpuset_effective']=read('/sys/fs/cgroup/cpuset.cpus.effective')
    out['perf_event_paranoid']=read('/proc/sys/kernel/perf_event_paranoid')
    out['ptrace_scope']=read('/proc/sys/kernel/yama/ptrace_scope')
    return out

def discovered_pids():
    procs=[]
    for ent in P('/proc').iterdir():
        if not ent.name.isdigit():continue
        p=process_info(int(ent.name))
        if p and (p['role_hint']!='unknown' or re.search(r'sglang|mooncake|nccl|torchrun',p['comm'],re.I)):
            procs.append(p)
    return sorted(procs,key=lambda p:p['pid'])

def irq_map():
    data=[]; txt=read('/proc/interrupts',750000)
    for line in txt.splitlines()[1:]:
        if ':' not in line:continue
        idx,rest=line.split(':',1)
        if not idx.strip().isdigit():continue
        parts=rest.split(); counts=[]
        for x in parts:
            if x.isdigit():counts.append(int(x))
            else: break
        label=' '.join(parts[len(counts):])
        if not re.search(r'mlx|roce|rdma|ib_|eth|enp|ens|hns|hinic|bnxt|irdma',label,re.I):continue
        irq=idx.strip()
        data.append({'irq':int(irq),'name':label,'total_count':sum(counts),
                     'smp_affinity_list':read(f'/proc/irq/{irq}/smp_affinity_list')})
    return data

def sample(pids,sec):
    a={ (r['pid'],r['tid'],r['start_ticks']):r for pid in pids for r in snapshot(pid)}
    time.sleep(sec)
    b={ (r['pid'],r['tid'],r['start_ticks']):r for pid in pids for r in snapshot(pid)}
    out=[]
    for key,v in b.items():
        prev=a.get(key)
        if prev:
            v['cpu_pct_one_core']=round((v['sched_runtime_ns']-prev['sched_runtime_ns'])/(sec*1e9)*100,2)
            v['runqueue_wait_ms']=round((v['runqueue_wait_ns']-prev['runqueue_wait_ns'])/1e6,3)
            v['voluntary_ctx_delta']=v['voluntary_ctx']-prev['voluntary_ctx']
            v['involuntary_ctx_delta']=v['involuntary_ctx']-prev['involuntary_ctx']
        else:v['new_thread']=True
        out.append(v)
    return sorted(out,key=lambda v:(-v.get('cpu_pct_one_core',0),v['tid']))

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('stage',choices=['hardware','processes','threads','irq'])
    ap.add_argument('--pids',nargs='*',type=int,default=[])
    ap.add_argument('--seconds',type=float,default=2.0)
    ap.add_argument('--out',help='write JSON here; stdout otherwise')
    ap.add_argument('--csv',help='write thread identification placeholder CSV (threads stage)')
    args=ap.parse_args()
    if args.seconds<0.2 or args.seconds>30:ap.error('--seconds must be 0.2..30')
    if args.stage=='hardware':data=hardware()
    elif args.stage=='processes':data={'processes':discovered_pids()}
    elif args.stage=='irq':
        first={x['irq']:x for x in irq_map()}
        time.sleep(args.seconds)
        second=irq_map()
        for x in second:
            previous=first.get(x['irq'])
            x['delta_count']=max(0,x['total_count']-previous['total_count']) if previous else None
            x['rate_per_sec']=round(x['delta_count']/args.seconds,2) if x['delta_count'] is not None else None
        data={'seconds':args.seconds,'irqs':second}
    else:
        pids=args.pids or [p['pid'] for p in discovered_pids() if p['role_hint']!='unknown']
        if not pids: ap.error('No PIDs found; supply --pids explicitly')
        data={'seconds':args.seconds,'pids':pids,'threads':sample(pids,args.seconds)}
    result={'timestamp_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(), 'stage':args.stage,
            'hostname':os.uname().nodename,'uid':os.geteuid(),'data':data}
    if args.csv and args.stage!='threads': ap.error('--csv is only for threads stage')
    if args.csv:
        import collections
        rows=result['data']['threads']
        counts=collections.Counter((r['pid'],r['comm']) for r in rows)
        path=P(args.csv);path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('w',newline='') as f:
            fields=['host_pid','host_tid','start_ticks','nspid','comm','same_name_count','thread_class','confidence','evidence','cpu_pct','runqueue_wait_ms','last_cpu','allowed_cpus','notes']
            w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
            for r in rows:
                w.writerow({'host_pid':r['pid'],'host_tid':r['tid'],'start_ticks':r['start_ticks'],
                            'nspid':r['nspid'],'comm':r['comm'],'same_name_count':counts[(r['pid'],r['comm'])],
                            'thread_class':'unknown','confidence':'unknown','evidence':'not yet profiled',
                            'cpu_pct':r.get('cpu_pct_one_core',''),'runqueue_wait_ms':r.get('runqueue_wait_ms',''),
                            'last_cpu':r['last_cpu'],'allowed_cpus':r['allowed_cpus'],
                            'notes':'classification requires source/stack/timing corroboration'})
    payload=json.dumps(result,ensure_ascii=False,indent=2)
    if args.out:
        dest=P(args.out);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(payload+'\n')
        print(dest)
    else: print(payload)

if __name__=='__main__':main()
