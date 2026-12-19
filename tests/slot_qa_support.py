"""Private-workspace product tests use only the real local server and synthetic data."""
from __future__ import annotations

from dataclasses import dataclass
import http.client
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import signal
import subprocess
import sys
import tempfile
from threading import Thread
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
ADDR="127.0.0.1"
LISTEN=re.compile(r"^Slot Lab: http://127\.0\.0\.1:(\d+)$")


@dataclass(frozen=True)
class LocalReply:
    status: int
    headers: dict
    body: bytes

    def json(self):
        media=self.headers.get("content-type","")
        if not media.startswith("application/json"):
            raise AssertionError((self.status,media,self.body[:250]))
        return json.loads(self.body)


class SlotProcess:
    def __init__(self, path:Path, *, source=ROOT):
        self.file=path
        self.source=source
        self.process=None
        self.port=None
        self.stream=None
        self.observed=[]

    @property
    def origin(self):
        assert self.port
        return f"http://{ADDR}:{self.port}"

    def start(self,port=0):
        if self.process is not None:
            raise RuntimeError("The previous server is active")
        self.port=None; incoming=Queue(); self.observed.clear()
        cmd=[os.getenv("SL_SERVER_PYTHON",sys.executable),"-u","-B",str(self.source/"server.py"),
             "--db",str(self.file),"--port",str(port)]
        self.process=subprocess.Popen(cmd,cwd=self.file.parent,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,env={**os.environ,"PYTHONIOENCODING":"utf-8"},encoding="utf-8",errors="replace")
        output=self.process.stdout
        assert output
        def follow():
            for value in output:
                line=value.rstrip("\r\n")
                self.observed.append(line)
                incoming.put(line)
            incoming.put(None)
        self.stream=Thread(target=follow,daemon=True)
        self.stream.start()
        deadline=time.monotonic()+8
        try:
            while time.monotonic() < deadline:
                try:line=incoming.get(timeout=max(.01,deadline-time.monotonic()))
                except Empty:break
                if line is None:break
                match=LISTEN.fullmatch(line)
                if match:
                    self.port=int(match[1]); return self
            raise RuntimeError("Slot Lab did not start: "+" | ".join(self.observed))
        except BaseException:
            self.stop(); raise

    def stop(self):
        running,self.process=self.process,None
        if running is None:return
        try:
            if running.poll() is None:
                if os.name=="posix":running.send_signal(signal.SIGINT)
                else:running.terminate()
            return running.wait(timeout=5)
        except subprocess.TimeoutExpired:
            running.kill()
            running.wait(timeout=3)
            raise
        finally:
            if self.stream:
                self.stream.join(timeout=2); self.stream=None
            if running.stdout:
                running.stdout.close()

    def api(self,method,resource,data=None):
        assert self.port and resource.startswith("/")
        conn=http.client.HTTPConnection(ADDR,self.port,timeout=8)
        kwargs={}
        if data is not None:
            kwargs.update(headers={"Content-Type":"application/json","Origin":self.origin},
                          body=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False,allow_nan=False).encode())
        try:
            conn.request(method,resource,**kwargs)
            r=conn.getresponse()
            return LocalReply(r.status,{k.lower():v for k,v in r.getheaders()},r.read())
        finally:
            conn.close()

    def disk(self):
        if not self.file.exists():return None
        return (self.file.read_bytes(),self.file.stat().st_mtime_ns)

    def cli(self,*operands):
        cmd=[os.getenv("SL_SERVER_PYTHON",sys.executable),"-B","-E","-s","-S",str(self.source/"server.py"),*map(str,operands)]
        return subprocess.run(cmd,cwd=self.file.parent,check=False,capture_output=True,encoding="utf-8",timeout=12)


class SlotAcceptance(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix="slot-lab-test-")
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)/"Проверка с пробелами"; self.folder.mkdir()
        self.app=SlotProcess(self.folder/"Вымышленная студия.json")
        self.addCleanup(self.app.stop)
        self.app.start()

    def api(self,method,path,body=None,expect=200):
        answer=self.app.api(method,path,body)
        self.assertEqual(answer.status,expect,answer.body[:300])
        return answer.json()

    def state(self):
        state=self.api("GET","/api/state")
        self.assertIs(type(state["revision"]),int)
        return state

    def cas(self,method,path,body=None,*,rev=None,expect=200):
        if rev is None:rev=self.state()["revision"]
        return self.api(method,path,{"revision":rev,**(body or {})},expect)
