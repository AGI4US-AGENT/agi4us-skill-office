"""Schema-limited album upload queue served by the host's trusted hook.

Only fixed album programming is supported: no shell commands or executable job
payloads. Pending jobs are claimed once. Interrupted/failed writes never retry
an erase automatically. The monitor's existing maintenance ACK owns serial handoff.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
import uuid
from lifecycle import atomic_json

ROOT=Path(__file__).resolve().parent
STATE=Path.home()/'.agent-screen-monitor'
PORT_PATTERN=re.compile(r'(?:COM[1-9][0-9]*|/dev/tty(?:ACM|USB|S)[0-9]+)',re.I)


def _job_id(value):
    if not re.fullmatch(r'[a-f0-9]{32}',value): raise ValueError('invalid job id')
    return value


def _valid_port(port):
    return isinstance(port,str) and bool(PORT_PATTERN.fullmatch(port))


def enqueue(manifest_path,port=None,verify='sample',state=STATE):
    from album import load_bundle
    if port is not None and not _valid_port(port):
        raise ValueError('port must be a COM or /dev/tty device name')
    if verify not in ('sample','full'): raise ValueError('invalid verification mode')
    path=Path(manifest_path).resolve();manifest,payload=load_bundle(path)
    job_id=uuid.uuid4().hex
    request={'schema':'msu2-album-upload-v1','operation':'flash-album','job_id':job_id,
             'manifest':str(path),'profile':manifest['profile'],'sha256':manifest['sha256'],
             'manifest_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
             'port':port,'verify':verify,'created':time.time()}
    atomic_json(state/'uploads'/f'{job_id}.queued.json',request)
    return job_id


def status(job_id,state=STATE):
    job_id=_job_id(job_id);folder=state/'uploads'
    for suffix in ('result','running','queued'):
        path=folder/f'{job_id}.{suffix}.json'
        if path.exists():
            value=json.loads(path.read_text(encoding='utf-8'))
            return {'state':suffix,**value}
    raise FileNotFoundError('upload job not found')


def dispatch(root=ROOT,state=STATE):
    """Called in the normal host hook context; returns without waiting for Flash."""
    if not any((state/'uploads').glob('*.queued.json')): return
    from hooks.state_hook import _locked
    try:
        with _locked(state/'upload-dispatch',timeout=.05):
            stamp=state/'upload-dispatch.json'
            try: last=json.loads(stamp.read_text()).get('time',0)
            except FileNotFoundError: last=0
            if time.time()-last<5: return
            atomic_json(stamp,{'time':time.time()})
            # This launcher runs from the reviewed hook, not the sandboxed agent
            # shell. Detach so a completed tool call cannot terminate a write.
            from scripts.launch import _spawn_wmi,_spawn_detached
            interpreter=Path(sys.executable)
            if os.name=='nt':
                windowless=interpreter.with_name('pythonw.exe')
                if windowless.exists(): interpreter=windowless
            argv=[str(interpreter),str(root/'upload_jobs.py'),'worker']
            if not _spawn_wmi(subprocess.list2cmdline(argv)): _spawn_detached(argv)
    except TimeoutError:
        return  # another hook owns the startup latch


def _validate(request,job_id):
    if (request.get('schema')!='msu2-album-upload-v1' or request.get('operation')!='flash-album'
            or request.get('job_id')!=job_id): raise ValueError('invalid upload job schema')
    if not isinstance(request.get('created'),(int,float)) or not 0<=time.time()-request['created']<=3600:
        raise ValueError('upload request expired or has invalid time')
    port=request.get('port')
    if port is not None and not _valid_port(port):
        raise ValueError('invalid device port')
    if request.get('verify') not in ('sample','full'): raise ValueError('invalid verification mode')
    if not Path(request['manifest']).is_absolute(): raise ValueError('manifest path must be absolute')
    from album import load_bundle
    path=Path(request['manifest']);manifest,payload=load_bundle(path)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=request.get('manifest_sha256'):
        raise ValueError('manifest changed since upload was requested')
    if manifest['sha256']!=request.get('sha256') or manifest['profile']!=request.get('profile'):
        raise ValueError('album changed since upload was requested')
    return manifest,payload


def refresh_monitors(progress=print):
    """Apply updated reader code in known monitors without user-run scripts."""
    import runpy
    specifications=[(ROOT,STATE,Path.home()/'agent-moniter-screen'/'agent-screen-monitor'),
        (Path.home()/'.codex/plugins/cache/made68-light/made68-status-light/1.0.0',
         Path.home()/'.made68-status-light',Path.home()/'made68-status-light')]
    for root,directory,legacy in specifications:
        if not (root/'lifecycle.py').exists() or not (directory/'monitor.lock').exists(): continue
        api=runpy.run_path(str(root/'lifecycle.py'))
        backend=api['native_processes']()
        if api['prepare_monitor'](root,directory,backend,(legacy,)): continue
        interpreter=Path(sys.executable)
        if os.name=='nt':
            windowless=interpreter.with_name('pythonw.exe')
            if windowless.exists(): interpreter=windowless
        env=dict(os.environ,STATUS_MONITOR_MANAGED='1')
        kwargs={'start_new_session':True} if os.name!='nt' else {}
        with (directory/'monitor_process.log').open('a',encoding='utf-8') as log:
            child=subprocess.Popen([str(interpreter),str(root/'main.py')],cwd=str(root),env=env,
                stdin=subprocess.DEVNULL,stdout=log,stderr=log,close_fds=True,**kwargs)
        deadline=time.monotonic()+5
        while True:
            try: stamp=json.loads((directory/'monitor-process.json').read_text())
            except FileNotFoundError: stamp={}
            if stamp.get('pid')==child.pid and api['same_process'](backend,stamp): break
            if child.poll() is not None or time.monotonic()>deadline:
                raise RuntimeError(f'monitor refresh did not become ready: {directory}')
            time.sleep(.1)
        progress(f'refreshed monitor {root.name} pid={child.pid}')


def execute(request,job_id,state=STATE,progress=print):
    from album import reserve_device,program
    from msu2link import MSU2,LinkError,scan_ports
    manifest,payload=_validate(request,job_id)
    refresh_monitors(progress)
    import msu2link
    msu2link.debug_log=progress
    with reserve_device(state):
        progress('monitor released serial; opening device')
        port=request.get('port')
        if port:
            matches=scan_ports(port=port)
            if not matches: raise LinkError(f'no MSN device on {port}')
            link=MSU2(port)
            if link.device_type is None: link.device_type=matches[0][1]
        else: link=MSU2.find()
        if link is None: raise LinkError('no MSN device found')
        try: result=program(link,manifest,payload,verify=request['verify'],progress=progress)
        finally: link.close()
    atomic_json(Path(request['manifest']).parent/'flash-result.json',result)
    return result


def work(state=STATE,executor=None):
    from hooks.state_hook import _locked
    executor=executor or execute
    folder=state/'uploads';folder.mkdir(parents=True,exist_ok=True)
    try:
        with _locked(state/'upload-worker',timeout=.05):
            for queued in sorted(folder.glob('*.queued.json')):
                job_id=queued.name.split('.')[0]
                try: _job_id(job_id)
                except ValueError: continue
                running=folder/f'{job_id}.running.json'
                # A stale running record could be a partial write. Do not retry.
                if running.exists() or (folder/f'{job_id}.result.json').exists(): continue
                queued.rename(running)
                log_path=folder/f'{job_id}.log'
                with log_path.open('a',encoding='utf-8') as log:
                    def report(message):
                        log.write(time.strftime('%H:%M:%S ')+message+'\n');log.flush()
                        atomic_json(folder/f'{job_id}.progress.json',{'job_id':job_id,
                                    'message':message,'updated':time.time()})
                    try:
                        request=json.loads(running.read_text(encoding='utf-8'))
                        report('upload started')
                        result=executor(request,job_id,state,report)
                        outcome={'job_id':job_id,'success':True,'result':result,'completed':time.time()}
                        report('upload verified; serial released back to monitor')
                    except Exception as exc:
                        log.write(traceback.format_exc());log.flush()
                        outcome={'job_id':job_id,'success':False,'error':str(exc),'completed':time.time(),
                                 'automatic_retry':False}
                    atomic_json(folder/f'{job_id}.result.json',outcome)
    except TimeoutError: pass  # a worker is already serving the queue


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    submit=sub.add_parser('submit');submit.add_argument('manifest',type=Path)
    submit.add_argument('--port');submit.add_argument('--verify',choices=('sample','full'),default='sample')
    submit.add_argument('--write',action='store_true')
    check=sub.add_parser('status');check.add_argument('job_id')
    sub.add_parser('worker')
    args=parser.parse_args()
    if args.command=='submit':
        if not args.write: parser.error('submit requires --write for the approved album')
        job_id=enqueue(args.manifest,args.port,args.verify)
        print(json.dumps({'job_id':job_id,'state':'queued','instruction':'A following normal hook invocation starts the native uploader.'}))
    elif args.command=='status': print(json.dumps(status(args.job_id),ensure_ascii=False,indent=2))
    else: work()

if __name__=='__main__':
    try: main()
    except Exception:
        STATE.mkdir(parents=True,exist_ok=True)
        with (STATE/'upload-worker-errors.log').open('a',encoding='utf-8') as log: log.write(traceback.format_exc())
        if sys.stderr is not None: traceback.print_exc()
        sys.exit(1)
