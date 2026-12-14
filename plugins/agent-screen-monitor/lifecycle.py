"""Host-process lifetime tracking shared by the launcher and monitor.

Owner files are per PID + creation time, so concurrent SessionStart events do
not overwrite each other and PID reuse cannot keep a monitor alive. SessionEnd
never removes an owner: closing a chat is different from closing the host app.

Windows uses the Win32 API; Linux reads /proc. Both backends expose the same
snapshot/describe/stop interface so the launcher and guard stay platform-neutral.
"""
from __future__ import annotations
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shlex
import signal
import sys
import tempfile
import time


class WindowsProcesses:
    def __init__(self):
        from ctypes import wintypes as w
        self.w = w
        self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        self.nt = ctypes.WinDLL('ntdll')
        self.k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        self.k.OpenProcess.restype = w.HANDLE
        self.k.CloseHandle.argtypes = [w.HANDLE]
        self.k.GetProcessTimes.argtypes = [w.HANDLE] + [ctypes.POINTER(w.FILETIME)] * 4
        self.k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        self.k.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
        self.k.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
        self.nt.NtQueryInformationProcess.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.ULONG, ctypes.POINTER(w.ULONG)]
        self.nt.NtQueryInformationProcess.restype = ctypes.c_long

    def snapshot(self):
        w = self.w
        class Entry(ctypes.Structure):
            _fields_ = [('dwSize',w.DWORD),('cntUsage',w.DWORD),('th32ProcessID',w.DWORD),
                        ('th32DefaultHeapID',ctypes.c_size_t),('th32ModuleID',w.DWORD),
                        ('cntThreads',w.DWORD),('th32ParentProcessID',w.DWORD),
                        ('pcPriClassBase',w.LONG),('dwFlags',w.DWORD),('szExeFile',w.WCHAR*260)]
        self.k.CreateToolhelp32Snapshot.argtypes = [w.DWORD,w.DWORD]
        self.k.CreateToolhelp32Snapshot.restype = w.HANDLE
        self.k.Process32FirstW.argtypes = [w.HANDLE,ctypes.POINTER(Entry)]
        self.k.Process32NextW.argtypes = [w.HANDLE,ctypes.POINTER(Entry)]
        handle = self.k.CreateToolhelp32Snapshot(2,0)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        records = {}
        try:
            entry=Entry(); entry.dwSize=ctypes.sizeof(entry)
            more=self.k.Process32FirstW(handle,ctypes.byref(entry))
            while more:
                records[entry.th32ProcessID] = {'pid':entry.th32ProcessID,
                    'parent':entry.th32ParentProcessID,'name':entry.szExeFile.lower()}
                more=self.k.Process32NextW(handle,ctypes.byref(entry))
        finally:
            self.k.CloseHandle(handle)
        return records

    def describe(self, pid, command=False):
        handle=self.k.OpenProcess(0x1000,False,int(pid))
        if not handle:
            error=ctypes.get_last_error()
            if error in (87,1168):
                return None
            raise ctypes.WinError(error)
        try:
            code=self.w.DWORD()
            if not self.k.GetExitCodeProcess(handle,ctypes.byref(code)):
                raise ctypes.WinError(ctypes.get_last_error())
            if code.value != 259:
                return None
            times=[self.w.FILETIME() for _ in range(4)]
            if not self.k.GetProcessTimes(handle,*[ctypes.byref(t) for t in times]):
                raise ctypes.WinError(ctypes.get_last_error())
            size=self.w.DWORD(32768);image=ctypes.create_unicode_buffer(size.value)
            if not self.k.QueryFullProcessImageNameW(handle,0,image,ctypes.byref(size)):
                raise ctypes.WinError(ctypes.get_last_error())
            result={'pid':int(pid),'created':(times[0].dwHighDateTime<<32)|times[0].dwLowDateTime,
                    'image':image.value}
            if command:
                class UnicodeString(ctypes.Structure):
                    _fields_=[('Length',ctypes.c_ushort),('MaximumLength',ctypes.c_ushort),('Buffer',ctypes.c_void_p)]
                needed=self.w.ULONG()
                self.nt.NtQueryInformationProcess(handle,60,None,0,ctypes.byref(needed))
                if not needed.value:
                    raise OSError('Cannot inspect process command line')
                buffer=ctypes.create_string_buffer(needed.value)
                status=self.nt.NtQueryInformationProcess(handle,60,buffer,len(buffer),ctypes.byref(needed))
                if status < 0:
                    raise OSError(f'Cannot inspect process command line: NTSTATUS {status:#x}')
                value=UnicodeString.from_buffer(buffer)
                result['command']=ctypes.wstring_at(value.Buffer,value.Length//2)
            return result
        finally:
            self.k.CloseHandle(handle)

    def stop(self, identity):
        # Revalidate creation time immediately before opening a terminate handle.
        if not same_process(self,identity):
            return
        handle=self.k.OpenProcess(0x1001,False,identity['pid'])
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            times=[self.w.FILETIME() for _ in range(4)]
            if not self.k.GetProcessTimes(handle,*[ctypes.byref(t) for t in times]):
                raise ctypes.WinError(ctypes.get_last_error())
            created=(times[0].dwHighDateTime<<32)|times[0].dwLowDateTime
            if created != identity['created']:
                raise RuntimeError('PID changed while replacing monitor')
            if not self.k.TerminateProcess(handle,0):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.k.CloseHandle(handle)


class PosixProcesses:
    """Linux process table backend (/proc); creation time is the kernel's
    start-time tick count, which is stable for a process and differs on PID
    reuse within the same boot."""

    def __init__(self):
        self.root = Path('/proc')

    @staticmethod
    def _stat(pid):
        text = (Path('/proc') / str(int(pid)) / 'stat').read_text()
        close = text.rfind(')')
        if close < 0:
            raise ValueError('malformed /proc stat')
        name = text[text.find('(') + 1:close]
        fields = text[close + 2:].split()
        return name, fields

    def snapshot(self):
        records = {}
        try:
            entries = list(self.root.iterdir())
        except OSError:
            return records
        for entry in entries:
            if not entry.name.isdigit():
                continue
            try:
                name, fields = self._stat(entry.name)
                records[int(entry.name)] = {'pid': int(entry.name),
                                            'parent': int(fields[1]),
                                            'name': name.lower()}
            except (OSError, ValueError, IndexError):
                continue
        return records

    def describe(self, pid, command=False):
        pid = int(pid)
        try:
            name, fields = self._stat(pid)
        except (OSError, ValueError):
            return None
        if not fields or fields[0] == 'Z':
            return None
        try:
            image = os.readlink(self.root / str(pid) / 'exe')
        except OSError:
            try:
                raw = (self.root / str(pid) / 'cmdline').read_bytes()
                image = raw.split(b'\0', 1)[0].decode('utf-8', 'replace')
            except OSError:
                return None
            if not image:
                return None
        result = {'pid': pid, 'created': int(fields[19]), 'image': image}
        if command:
            try:
                raw = (self.root / str(pid) / 'cmdline').read_bytes()
            except OSError:
                raw = b''
            argv = [part.decode('utf-8', 'replace') for part in raw.split(b'\0') if part]
            result['command'] = ' '.join(shlex.quote(part) for part in argv)
        return result

    def stop(self, identity):
        # SIGTERM, then SIGKILL if the process is still the same one.
        if not same_process(self, identity):
            return
        pid = identity['pid']
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if not same_process(self, identity):
                return
            time.sleep(0.05)
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def native_processes():
    return WindowsProcesses() if os.name == 'nt' else PosixProcesses()


def same_process(backend, identity):
    current=backend.describe(identity['pid'])
    return bool(current and current['created']==identity['created'] and
                current['image'].casefold()==identity['image'].casefold())


def _basename(image):
    """Basename for either path flavour (tests and logs mix Windows/POSIX)."""
    return str(image).replace('\\','/').rsplit('/',1)[-1].lower()


def family(image, command=''):
    name=_basename(image)
    if name in ('codex.exe','codex'): return 'CODEX'
    if name in ('claude.exe','claude'): return 'CLAUDE'
    if name in ('grok.exe','agi4us.exe','grok-build.exe','grok','agi4us','grok-build'):
        return 'AGI4US'
    if name in ('node.exe','node','bun.exe','bun','deno.exe','deno'):
        text=command.lower().replace('\\','/')
        if '/agi4us/' in text or '/@agi4us/' in text or '/grok-build/' in text: return 'AGI4US'
        if '/@anthropic-ai/claude-code/' in text or '/claude-code/' in text: return 'CLAUDE'
        if '/@openai/codex' in text or '/openai/codex' in text: return 'CODEX'
    return None


def choose_owner(backend, start_pid, event=None):
    records=backend.snapshot(); chain=[];seen=set();pid=start_pid
    while pid and pid not in seen and pid in records:
        seen.add(pid)
        try:
            process=backend.describe(pid,command=True)
        except OSError:
            process=None
        if process:
            kind=family(process['image'],process.get('command',''))
            if kind: chain.append((kind,process))
        pid=records[pid]['parent']
    hint=str((event or {}).get('transcript_path') or '').lower().replace('\\','/')
    expected=('CODEX' if '/.codex/' in hint else 'CLAUDE' if '/.claude/' in hint
              else 'AGI4US' if '/.agi4us/' in hint else None)
    chain=[entry for entry in chain if expected is None or entry[0]==expected]
    if not chain:
        raise RuntimeError('No supported Codex/Claude/agi4us host process found in hook ancestry')
    kind,owner=chain[-1]  # outermost matching host, not a short-lived child CLI
    # A shared Codex daemon may not descend from the desktop app. Prefer a
    # unique desktop root; exclude CLI bin/resources paths and Electron helpers.
    if kind=='CODEX' and any(row['name']=='codex.exe' for row in records.values()):
        desktop=[]
        for pid,row in records.items():
            if row['name']!='codex.exe': continue
            parent=records.get(row['parent'],{})
            if parent.get('name')=='codex.exe': continue
            try: candidate=backend.describe(pid,command=True)
            except OSError: continue
            if not candidate: continue
            image=candidate['image'].lower().replace('\\','/')
            if '/bin/' in image or '/resources/' in image: continue
            if '--type=' in candidate.get('command',''): continue
            desktop.append(candidate)
        if len(desktop)==1: owner=desktop[0]
    return {**{k:owner[k] for k in ('pid','created','image')},'host':kind}


def atomic_json(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream: json.dump(value,stream)
        os.replace(name,path)
    finally: Path(name).unlink(missing_ok=True)


def register_owner(directory, backend, event=None):
    owner=choose_owner(backend,os.getpid(),event)
    atomic_json(directory/'owners'/f"{owner['host']}-{owner['pid']}-{owner['created']}.json",owner)
    return owner


def code_version(root):
    digest=hashlib.sha256()
    paths=[*[p for p in sorted(root.glob('*.py')) if not p.name.startswith(('test_', 'selftest'))],
           *sorted((root/'watchers').glob('*.py'))]
    for path in paths: digest.update(path.read_bytes())
    return digest.hexdigest()


def _is_python(image):
    name=_basename(image)
    if os.name=='nt':
        return name in ('python.exe','pythonw.exe')
    return name.startswith('python')


def _runs_script(process, allowed):
    """True when the command line invokes one of the allowed monitor scripts.
    Works with both quoted Windows paths and POSIX argv quoting; arbitrary
    substrings are insufficient to authorize terminating Python."""
    command=process.get('command') or ''
    try:
        args=shlex.split(command,posix=(os.name!='nt'))
    except ValueError:
        args=command.split()
    normalized={os.path.normcase(os.path.abspath(str(path))) for path in allowed}
    for arg in args:
        arg=arg.strip('"\'')
        if not arg or arg.startswith('-'): continue
        try: candidate=os.path.normcase(os.path.abspath(arg))
        except (OSError,ValueError): continue
        if candidate in normalized: return True
    return False


def prepare_monitor(root,directory,backend,legacy_roots=()):
    """Replace an older *verified* monitor once, on the next host startup."""
    try: pid=int((directory/'monitor.lock').read_text().strip())
    except FileNotFoundError: return
    process=backend.describe(pid,command=True)
    if not process: return
    allowed=[p/'main.py' for p in (root,*legacy_roots)]
    if not _is_python(process['image']) or not _runs_script(process,allowed):
        raise RuntimeError('Refusing to replace an unrecognized process in monitor.lock')
    try: stamp=json.loads((directory/'monitor-process.json').read_text())
    except FileNotFoundError: stamp={}
    if stamp.get('version')==code_version(root) and stamp.get('created')==process['created']:
        return True
    backend.stop(process)
    deadline=time.monotonic()+2
    while same_process(backend,process):
        if time.monotonic()>deadline: raise TimeoutError('Old monitor did not exit')
        time.sleep(.05)
    # A hard stop skips atexit. Remove only this stopped process's lock.
    if (directory/'monitor.lock').exists() and (directory/'monitor.lock').read_text().strip()==str(pid):
        (directory/'monitor.lock').unlink()


class Guard:
    def __init__(self,directory,root,log,backend=None,managed=None):
        self.directory=directory;self.log=log
        self.backend=backend or native_processes()
        self.managed=bool(os.environ.get('STATUS_MONITOR_MANAGED')) if managed is None else managed
        self.last_check=0.;self.cached=True
        if self.managed:
            identity=self.backend.describe(os.getpid())
            if not identity: raise RuntimeError('Cannot identify monitor process')
            atomic_json(directory/'monitor-process.json',{**identity,'version':code_version(root)})
            log('host lifecycle enabled')

    def alive(self):
        if not self.managed: return True  # explicit manual/preview runs stay manual
        if time.monotonic()-self.last_check<1: return self.cached
        self.last_check=time.monotonic()
        active=False
        for path in (self.directory/'owners').glob('*.json'):
            try:
                owner=json.loads(path.read_text())
                if same_process(self.backend,owner): active=True
                else: path.unlink(missing_ok=True)
            except (OSError,ValueError,KeyError) as exc:
                # Unreadable is not the same as exited. Diagnose and retry.
                self.log(f'host lifecycle check failed: {exc!r}')
                active=True
        if not active: self.log('all registered host processes exited; monitor stopping')
        self.cached=active
        return active


_SINGLETON_HANDLES=[]

def acquire_singleton(directory,backend=None):
    """Hold an OS lock for the monitor's whole life, including slow startup."""
    directory.mkdir(parents=True,exist_ok=True)
    handle=(directory/'monitor-instance.lock').open('a+b')
    if not handle.tell(): handle.write(b'0');handle.flush()
    handle.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    try:
        backend=backend or native_processes()
        try: prior=int((directory/'monitor.lock').read_text().strip())
        except FileNotFoundError: prior=None
        if prior and prior!=os.getpid() and backend.describe(prior):
            handle.close()
            return False
        (directory/'monitor.lock').write_text(str(os.getpid()),encoding='ascii')
    except Exception:
        handle.close()
        raise
    _SINGLETON_HANDLES.append(handle)
    import atexit
    def release():
        try:
            path=directory/'monitor.lock'
            if path.exists() and path.read_text().strip()==str(os.getpid()): path.unlink()
        finally:
            handle.close()
    atexit.register(release)
    return True
