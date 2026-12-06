from __future__ import annotations
import os, queue, shutil, subprocess, threading, sys, time
from pathlib import Path

def discover_blender():
    env=os.getenv("BLENDER_EXECUTABLE")
    if env and Path(env).is_file(): return str(Path(env).resolve())
    found=shutil.which("blender")
    if found:return found
    candidates=[]
    if os.name=="nt":
        for base in (os.getenv("PROGRAMFILES"),os.getenv("PROGRAMFILES(X86)")):
            if base: candidates += sorted(Path(base,"Blender Foundation").glob("Blender */blender.exe"),reverse=True)
    elif sys.platform=="darwin": candidates=[Path("/Applications/Blender.app/Contents/MacOS/Blender")]
    return str(candidates[0]) if candidates and candidates[0].is_file() else None

class BlenderRunner:
    def __init__(self,executable=None,timeout=None): self.executable=executable or discover_blender();self.timeout=timeout or int(os.getenv("DESIGNFORGE_MAX_RUNTIME_SECONDS","300"));self._processes={};self._lock=threading.Lock()
    def run(self,job_id,script,log_file,on_progress):
        if not self.executable: raise FileNotFoundError("Blender was not found. Install Blender 4.x or set BLENDER_EXECUTABLE to blender.exe.")
        cmd=[self.executable,"--background","--factory-startup","--python",str(script)]
        with open(log_file,"w",encoding="utf-8") as log:
            p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",shell=False)
            script_error=False
            with self._lock:self._processes[job_id]=p
            lines=queue.Queue()
            def read_output():
                try:
                    for line in p.stdout:lines.put(line)
                finally:lines.put(None)
            threading.Thread(target=read_output,daemon=True,name=f"blender-log-{job_id[:8]}").start()
            deadline=time.monotonic()+self.timeout
            try:
                reader_done=False
                while p.poll() is None or not reader_done or not lines.empty():
                    if time.monotonic()>=deadline:
                        p.kill();p.wait(timeout=10)
                        return False,f"Generation exceeded {self.timeout} seconds"
                    try:line=lines.get(timeout=.2)
                    except queue.Empty:continue
                    if line is None:reader_done=True;continue
                    log.write(line);log.flush()
                    if line.startswith("Traceback (most recent call last)") or "Error: Python:" in line:script_error=True
                    if line.startswith("DESIGNFORGE_PROGRESS:"):
                        import json
                        try:on_progress(json.loads(line.split(":",1)[1]))
                        except Exception:pass
                code=p.wait(timeout=10)
                if code or script_error:return False,f"Blender script failed (exit code {code}); see generation.log"
                return True,None
            except subprocess.TimeoutExpired:
                p.kill()
                return False,f"Generation exceeded {self.timeout} seconds"
            finally:
                with self._lock:self._processes.pop(job_id,None)
    def cancel(self,job_id):
        with self._lock:p=self._processes.get(job_id)
        if p and p.poll() is None:p.terminate();return True
        return False
