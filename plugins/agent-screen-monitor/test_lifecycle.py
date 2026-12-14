"""Lifecycle regression tests use fake host processes; no real apps are stopped."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import lifecycle as life

class Processes:
    def __init__(self): self.rows={};self.parents={};self.stopped=[]
    def add(self,pid,image,created=1,parent=0,command=None):
        self.rows[pid]=dict(pid=pid,image=image,created=created,command=command or image)
        self.parents[pid]=parent
        return self.rows[pid]
    def snapshot(self):
        return {pid:dict(pid=pid,parent=self.parents[pid],name=life._basename(row['image'])) for pid,row in self.rows.items()}
    def describe(self,pid,command=False): return self.rows.get(pid)
    def stop(self,identity): self.stopped.append(identity['pid']);self.rows.pop(identity['pid'],None)

class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.directory=Path(self.tmp.name);self.root=Path(__file__).resolve().parent
        self.backend=Processes();self.backend.add(os.getpid(),r'C:\Python\python.exe')
    def owner(self,pid,kind):
        row=self.backend.add(pid,fr'C:\Apps\{kind}.exe')
        identity={k:row[k] for k in ('pid','created','image')};identity['host']=kind
        life.atomic_json(self.directory/'owners'/f'{pid}.json',identity)
        return identity
    def guard(self):
        return life.Guard(self.directory,self.root,lambda s:None,backend=self.backend,managed=True)
    def test_last_host_exits_stops_monitor(self):
        self.owner(100,'codex');self.owner(200,'claude');guard=self.guard()
        self.assertTrue(guard.alive())
        del self.backend.rows[100];guard.last_check=0
        self.assertTrue(guard.alive())
        del self.backend.rows[200];guard.last_check=0
        self.assertFalse(guard.alive())
    def test_pid_reuse_does_not_keep_monitor_alive(self):
        self.owner(100,'codex');self.backend.rows[100]['created']=2
        self.assertFalse(self.guard().alive())
    def test_manual_mode_stays_manual(self):
        guard=life.Guard(self.directory,self.root,lambda s:None,self.backend,managed=False)
        self.assertTrue(guard.alive())
    def test_unreadable_owner_is_diagnosed_not_assumed_dead(self):
        (self.directory/'owners').mkdir();(self.directory/'owners/bad.json').write_text('broken')
        logs=[];guard=life.Guard(self.directory,self.root,logs.append,self.backend,managed=True)
        self.assertTrue(guard.alive());self.assertTrue(any('check failed' in msg for msg in logs))
    def test_codex_desktop_preferred_over_shared_cli(self):
        self.backend.add(1,r'C:\OpenAI\Codex\bin\hash\codex.exe')
        self.backend.add(2,r'C:\OpenAI\Codex\Codex.exe')
        self.backend.add(3,r'C:\OpenAI\Codex\Codex.exe',parent=2,command='Codex.exe --type=renderer')
        self.backend.parents[os.getpid()]=1
        self.assertEqual(life.choose_owner(self.backend,os.getpid())['pid'],2)
    def test_cli_host_uses_outermost_host_not_short_lived_child(self):
        self.backend.add(1,r'C:\bin\claude.exe')
        self.backend.add(2,r'C:\bin\claude.exe',parent=1)
        self.backend.parents[os.getpid()]=2
        self.assertEqual(life.choose_owner(self.backend,os.getpid())['pid'],1)
    def test_grok_node_host(self):
        self.backend.add(1,r'C:\node\node.exe',command=r'node C:\npm\node_modules\@agi4us\cli\main.js')
        self.backend.parents[os.getpid()]=1
        self.assertEqual(life.choose_owner(self.backend,os.getpid())['host'],'AGI4US')
    def test_unknown_host_is_reported(self):
        with self.assertRaises(RuntimeError): life.choose_owner(self.backend,os.getpid())
    def test_sessionstart_deduplicates_same_host(self):
        self.backend.add(1,r'C:\bin\claude.exe');self.backend.parents[os.getpid()]=1
        life.register_owner(self.directory,self.backend);life.register_owner(self.directory,self.backend)
        self.assertEqual(len(list((self.directory/'owners').glob('*.json'))),1)
    def test_upgrade_replaces_only_verified_monitor(self):
        self.backend.add(12,r'C:\Python\pythonw.exe',command='pythonw.exe "'+str(self.root/'main.py')+'"')
        (self.directory/'monitor.lock').write_text('12')
        life.prepare_monitor(self.root,self.directory,self.backend)
        self.assertEqual(self.backend.stopped,[12])
        self.assertFalse((self.directory/'monitor.lock').exists())
    def test_unrelated_python_process_never_stopped(self):
        self.backend.add(12,r'C:\Python\pythonw.exe',command=r'pythonw.exe "C:\other\main.py"')
        (self.directory/'monitor.lock').write_text('12')
        with self.assertRaises(RuntimeError): life.prepare_monitor(self.root,self.directory,self.backend)
        self.assertEqual(self.backend.stopped,[])
    def test_up_to_date_monitor_not_restarted(self):
        row=self.backend.add(12,r'C:\Python\pythonw.exe',command='pythonw.exe "'+str(self.root/'main.py')+'"')
        (self.directory/'monitor.lock').write_text('12')
        life.atomic_json(self.directory/'monitor-process.json',{**row,'version':life.code_version(self.root)})
        self.assertTrue(life.prepare_monitor(self.root,self.directory,self.backend))
        self.assertEqual(self.backend.stopped,[])
    def test_real_child_exit_and_pid_identity(self):
        import subprocess, sys
        child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'])
        try:
            native=life.native_processes()
            identity=native.describe(child.pid)
            self.assertTrue(life.same_process(native,identity))
            life.atomic_json(self.directory/'owners/child.json',identity)
            guard=life.Guard(self.directory,self.root,lambda s:None,native,managed=True)
            self.assertTrue(guard.alive())
            child.terminate();child.wait(timeout=5)
            guard.last_check=0
            self.assertFalse(guard.alive())
        finally:
            if child.poll() is None: child.terminate();child.wait(timeout=5)

    def test_native_process_identity(self):
        native=life.native_processes();identity=native.describe(os.getpid(),command=True)
        self.assertTrue(life.same_process(native,identity))
        self.assertIn(os.getpid(),native.snapshot())
        self.assertIn('python',Path(identity['image']).name.lower())

    def test_native_process_family_and_ancestry(self):
        native=life.native_processes()
        name,fields=native._stat(os.getpid())
        self.assertEqual(native.snapshot()[os.getpid()]['parent'],int(fields[1]))
        self.assertEqual(life.family('/usr/bin/python3','python3 main.py'),None)
        self.assertEqual(life.family('/usr/bin/node','node /usr/lib/node_modules/@agi4us/cli.js'),'AGI4US')
        self.assertEqual(life.family('/home/me/.local/bin/claude'),'CLAUDE')
        self.assertEqual(life.family('/opt/codex/bin/codex'),'CODEX')

    def test_posix_stop_revalidates_identity(self):
        if os.name=='nt': return
        import subprocess,sys
        child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'])
        native=life.PosixProcesses();identity=native.describe(child.pid)
        try:
            native.stop(identity);child.wait(timeout=5)
            self.assertFalse(life.same_process(native,identity))
            self.assertFalse(native.describe(child.pid))
        finally:
            if child.poll() is None: child.kill();child.wait(timeout=5)

if __name__=='__main__': unittest.main()
