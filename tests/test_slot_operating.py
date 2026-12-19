"""Filesystem, launcher and real no-tzdata acceptance with temporary workspaces."""
from contextlib import contextmanager
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from slot_qa_support import LISTEN, ROOT, SlotProcess
from test_slot_appointments_http import WED,offer,rules,work


@unittest.skipUnless(os.name=="posix","These tests exercise POSIX shell and file modes")
class SlotOperating(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix="slot-lab-local-launch-"); self.addCleanup(temporary.cleanup)
        self.base=Path(temporary.name)
        self.home=self.base/"Временный профиль"; self.home.mkdir()
        self.cwd=self.base/"Не папка исходников"; self.cwd.mkdir()
        self.appdata=self.home/"Отдельные данные"
        self.env={k:v for k,v in os.environ.items() if not k.startswith("PYTHON")}
        self.python=os.environ.get("SL_SERVER_PYTHON",sys.executable)
        self.env.update(HOME=str(self.home),XDG_DATA_HOME=str(self.appdata),PYTHONDONTWRITEBYTECODE="1",
                        PYTHONNOUSERSITE="1",PYTHONIOENCODING="utf-8",SLOT_LAB_PYTHON=self.python)

    @contextmanager
    def managed(self,args,file,environment=None):
        output=self.base/"Служебное сообщение.txt"
        with output.open("wb") as stream:
            child=subprocess.Popen(args,cwd=self.cwd,stdin=subprocess.DEVNULL,stdout=stream,
                 stderr=subprocess.STDOUT,env=environment or self.env)
        try:
            end=time.monotonic()+8
            while time.monotonic()<end:
                lines=output.read_text(encoding="utf-8",errors="replace").splitlines()
                match=next((found for row in lines if (found:=LISTEN.fullmatch(row))),None)
                if match:
                    app=SlotProcess(file); app.port=int(match[1]); yield app; return
                self.assertIsNone(child.poll(),lines)
                time.sleep(.025)
            self.fail(output.read_text(encoding="utf-8",errors="replace"))
        finally:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
                try:self.assertEqual(child.wait(timeout=5),0,output.read_text(encoding="utf-8",errors="replace"))
                except subprocess.TimeoutExpired:
                    child.kill();child.wait(timeout=5);raise

    @staticmethod
    def save(app,rev=0):
        report=app.api("PUT","/api/workspace",{"revision":rev,**rules("UTC",{3:work(("08:00","10:00"))})})
        assert report.status==200,report.body
        return report.json()

    def test_explicit_cyrillic_path_leaves_no_default_workspace(self):
        target=self.cwd/"Учебный календарь с пробелами.json"
        with self.managed(["sh",str(ROOT/"run.sh"),"--db",str(target),"--port","0"],target) as app:
            self.assertFalse(target.exists())
            self.assertFalse(self.appdata.exists())
            before=app.api("GET","/api/state").json()
            self.assertEqual((before["schema"],before["revision"],before["zone"]),(1,0,"UTC"))
            self.assertEqual(app.api("POST","/api/suggest",{"revision":0,**offer()}).json()["suggestions"]["total"],0)
            self.assertFalse(target.exists())
            state=self.save(app); observed=app.disk()
            self.assertEqual(stat.S_IMODE(target.stat().st_mode)&0o077,0)
        with self.managed(["sh",str(ROOT/"run.sh"),"--db",str(target)],target) as reopened:
            self.assertEqual(reopened.api("GET","/api/state").json(),state)
            self.assertEqual(reopened.disk(),observed)
            data=reopened.api("POST","/api/suggest",{"revision":state["revision"],**offer()}).json()
            self.assertEqual([x["startTime"] for x in data["suggestions"]["slots"]],["08:00","08:30","09:00","09:30"])
        self.assertFalse(self.appdata.exists())

    def test_default_data_under_explicit_xdg_and_one_writer(self):
        if not sys.platform.startswith("linux"):self.skipTest("Default XDG example exercised on Linux")
        target=self.appdata/"slot-lab"/"workspace.json"
        args=["sh",str(ROOT/"run.sh")]
        with self.managed(args,target) as app:
            state=self.save(app); disk=app.disk()
            self.assertTrue(target.is_file())
            self.assertEqual(stat.S_IMODE(target.parent.stat().st_mode)&0o077,0)
            second=subprocess.run(args,cwd=self.cwd,env=self.env,capture_output=True,encoding="utf-8",timeout=8)
            self.assertNotEqual(second.returncode,0)
            self.assertIn("рабоч",second.stderr.lower())
            self.assertNotIn("Traceback",second.stderr)
            self.assertEqual(app.disk(),disk)
        with self.managed(args,target) as app:
            self.assertEqual(app.api("GET","/api/state").json(),state)
            self.assertEqual(app.disk(),disk)

    def test_true_utc_only_provider_when_no_tzdata_available(self):
        tzpath=self.base/"Пустой каталог TZ"; tzpath.mkdir()
        environment=self.env|{"PYTHONTZPATH":str(tzpath)}
        plain=self.base/"Без базы TZ.json"
        cmd=[self.python,"-B","-S",str(ROOT/"server.py"),"--db",str(plain),"--port","0"]
        with self.managed(cmd,plain,environment) as app:
            source=app.api("GET","/api/zones")
            self.assertEqual(source.status,200)
            self.assertEqual(source.json(),{"zones":["UTC"]})
            bad=app.api("PUT","/api/workspace",{"revision":0,**rules("Europe/Berlin",{3:work(("08:00","10:00"))})})
            self.assertEqual(bad.status,400)
            self.assertIsNone(app.disk())
            good=self.save(app); saved=app.disk()
            view=app.api("POST","/api/suggest",{"revision":good["revision"],**offer(step=None)})
            self.assertEqual(view.status,200)
            slots=view.json()["suggestions"]["slots"]
            self.assertEqual(len(slots),7)
            self.assertEqual({x["start"][-6:] for x in slots},{"+00:00"})
            self.assertEqual(app.disk(),saved)
