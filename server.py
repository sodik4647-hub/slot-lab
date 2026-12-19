"""Slot Lab standalone HTTP/CLI consumer; binds only local IPv4."""
from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from slot_data import SlotError,export_csv,list_zones
from slot_disk import LocalFile,StorageError,WORKSPACE_LIMIT,read_backup
from slot_store import SlotStore,StaleRevision,decode_backup,encode_backup,inspect_summary,json_bytes,parse_json

APP=Path(__file__).resolve().parent
STATIC={
    "/":("assets/index.html","text/html; charset=utf-8"),
    "/assets/style.css":("assets/style.css","text/css; charset=utf-8"),
    "/assets/app.js":("assets/app.js","text/javascript; charset=utf-8"),
    "/assets/mark.svg":("assets/mark.svg","image/svg+xml"),
    "/README.md":("README.md","text/plain; charset=utf-8"),
}
READ={"GET","HEAD"}
ROUTES={
    "/api/state":READ,"/api/zones":READ,"/api/backup":READ,
    "/api/workspace":{"PUT"},"/api/suggest":{"POST"},
    "/api/shortlist":{"POST"},
    "/api/diagnose":{"POST"},
    "/api/busy/resolve":{"POST"},
}
POLICY=("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")


class RequestError(Exception):
    def __init__(self,status,code,message,headers=None):
        super().__init__(message)
        self.status,self.code,self.headers=status,code,headers or {}


class LocalServer(ThreadingHTTPServer):
    daemon_threads=True

    def __init__(self,store,port):
        self.store=store
        super().__init__(("127.0.0.1",port),Handler)

    def get_request(self):
        client,peer=super().get_request()
        client.settimeout(8)
        return client,peer

    def handle_error(self,_request,_address):
        print("Локальная операция прервана.",file=sys.stderr)

    def server_close(self):
        try:
            super().server_close()
        finally:
            self.store.close()


class Handler(BaseHTTPRequestHandler):
    server_version="SlotLab"
    sys_version=""
    protocol_version="HTTP/1.0"

    def log_message(self,_format,*_args):
        return

    def _respond(self,status,data,mime,extra=None):
        self.send_response(status)
        headers={
            "Content-Type":mime,"Content-Length":str(len(data)),"Cache-Control":"no-store",
            "Content-Security-Policy":POLICY,"X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY",
            "Referrer-Policy":"no-referrer","Cross-Origin-Resource-Policy":"same-origin",
            "Permissions-Policy":"camera=(), microphone=(), geolocation=()","Connection":"close",
        }
        if extra:
            headers.update(extra)
        for key,value in headers.items():
            self.send_header(key,value)
        self.end_headers()
        if self.command!="HEAD":
            self.wfile.write(data)

    def _json(self,status,data,extra=None):
        self._respond(status,json_bytes(data),"application/json; charset=utf-8",extra)

    def _file(self,raw,mime,name):
        if isinstance(raw,str):
            raw=raw.encode("utf-8")
        self._respond(200,raw,mime,{"Content-Disposition":f'attachment; filename="{name}"'})

    def send_error(self,code,message=None,explain=None):
        if code==HTTPStatus.NOT_IMPLEMENTED:
            code=HTTPStatus.METHOD_NOT_ALLOWED
        self._json(code,{"error":"http","message":"HTTP-операция не поддерживается."})

    def _local_identity(self):
        port=self.server.server_port
        permitted={f"127.0.0.1:{port}",f"localhost:{port}"}
        if port==80:
            permitted|={"127.0.0.1","localhost"}
        hosts=self.headers.get_all("Host",[])
        if len(hosts)!=1 or hosts[0].lower() not in permitted:
            raise RequestError(403,"origin","Откройте напечатанный локальный адрес Slot Lab.")
        origins=self.headers.get_all("Origin",[])
        if origins and (len(origins)!=1 or origins[0].lower()!=f"http://{hosts[0].lower()}"):
            raise RequestError(403,"origin","Запрос не относится к открытому локальному приложению.")
        sites=self.headers.get_all("Sec-Fetch-Site",[])
        if sites and (len(sites)!=1 or sites[0] not in {"none","same-origin"}):
            raise RequestError(403,"origin","Запрос не относится к открытому локальному приложению.")

    def _payload(self,keys,optional=frozenset()):
        lengths=self.headers.get_all("Content-Length",[])
        if self.headers.get_all("Transfer-Encoding") or len(lengths)!=1 or re.fullmatch(r"[0-9]{1,9}",lengths[0]) is None:
            raise RequestError(400,"invalid","Укажите корректный размер JSON.")
        length=int(lengths[0])
        if length>WORKSPACE_LIMIT:
            raise RequestError(413,"too-large","Запрос слишком большой.")
        content=self.headers.get_all("Content-Type",[])
        if (len(content)!=1 or self.headers.get_content_type()!="application/json" or
                self.headers.get_content_charset() not in (None,"utf-8")):
            raise RequestError(415,"media","Ожидается UTF-8 application/json.")
        try:
            body=self.rfile.read(length)
        except TimeoutError as exc:
            raise RequestError(408,"timeout","Локальный запрос не дочитан вовремя.") from exc
        try:
            if len(body)!=length:
                raise ValueError("Incomplete body")
            obj=parse_json(body)
        except (ValueError,RecursionError) as exc:
            raise RequestError(400,"invalid","Не удалось прочитать JSON.") from exc
        if not isinstance(obj,dict) or not keys<=obj.keys()<=keys|optional:
            raise RequestError(400,"invalid","Проверьте обязательные поля запроса.")
        return obj

    def _static(self,path):
        name,mime=STATIC[path]
        try:
            target=(APP/name).resolve(strict=True)
            if not target.is_relative_to(APP):
                raise FileNotFoundError
            with target.open("rb") as handle:
                body=handle.read(WORKSPACE_LIMIT+1)
        except FileNotFoundError as exc:
            raise RequestError(404,"not-found","Файл интерфейса не найден.") from exc
        except (OSError,RuntimeError) as exc:
            raise StorageError("Интерфейс недоступен.") from exc
        if len(body)>WORKSPACE_LIMIT:
            raise StorageError("Файл интерфейса слишком большой.")
        self._respond(200,body,mime)

    def _route(self):
        self._local_identity()
        try:
            url=urlsplit(self.path)
        except ValueError as exc:
            raise RequestError(400,"invalid","Некорректный адрес.") from exc
        if url.scheme or url.netloc or url.query or url.fragment:
            raise RequestError(400,"invalid","Некорректный локальный адрес.")
        path=url.path
        allowed=READ if path in STATIC else ROUTES.get(path)
        if not allowed:
            raise RequestError(404,"not-found","Страница не найдена.")
        if self.command not in allowed:
            raise RequestError(405,"method","Метод не поддерживается.",{"Allow":", ".join(sorted(allowed))})
        if path in STATIC:
            return self._static(path)
        book=self.server.store
        if path=="/api/state":
            self._json(200,book.get())
        elif path=="/api/zones":
            self._json(200,{"zones":list_zones()})
        elif path=="/api/workspace":
            config=self._payload({"revision","zone","weekly","exceptions","busy"})
            self._json(200,book.put(**config))
        elif path=="/api/suggest":
            query=self._payload({"revision","fromDate","durationMinutes"},{"toDate","stepMinutes","format"})
            format_name=query.pop("format","json")
            if not isinstance(format_name,str) or format_name not in {"json","csv"}:
                raise SlotError("Выберите формат json или csv.")
            output=book.preview(**query)
            if format_name=="csv":
                self._file(export_csv(output["suggestions"]),"text/csv; charset=utf-8","slot-lab-suggestions.csv")
            else:
                self._json(200,output)
        elif path=="/api/shortlist":
            query=self._payload({"revision","fromDate","durationMinutes","selected"},
                                {"toDate","stepMinutes","format","comparisonZone"})
            format_name=query.pop("format","json")
            if not isinstance(format_name,str) or format_name not in {"json","text"}:
                raise SlotError("Выберите формат json или text.")
            output=book.shortlist(**query)
            if format_name=="text":
                self._file(output["shortlist"]["text"],"text/plain; charset=utf-8","slot-lab-shortlist.txt")
            else:
                self._json(200,output)
        elif path=="/api/diagnose":
            query=self._payload({"revision","date","startTime","durationMinutes"},{"stepMinutes"})
            self._json(200,book.explain_start(**query))
        elif path=="/api/busy/resolve":
            query=self._payload({"revision","startDate","startTime","endDate","endTime"})
            self._json(200,book.resolve_local_busy(**query))
        elif path=="/api/backup":
            self._file(book.backup(),"application/json; charset=utf-8","slot-lab-workspace.json")

    def _dispatch(self):
        try:
            try:
                self._route()
            except RequestError as exc:
                self._json(exc.status,{"error":exc.code,"message":str(exc)},exc.headers)
            except SlotError as exc:
                self._json(400,{"error":"invalid","message":str(exc)})
            except StaleRevision as exc:
                self._json(409,{"error":"stale","message":str(exc)})
            except StorageError as exc:
                self._json(503,{"error":"storage","message":str(exc)})
        except (BrokenPipeError,ConnectionResetError,TimeoutError):
            return

    do_GET=do_HEAD=do_PUT=do_POST=do_PATCH=do_DELETE=do_OPTIONS=do_TRACE=_dispatch


def backup_command(action,args):
    parser=argparse.ArgumentParser(prog=f"server.py {action}",description="Проверка или восстановление отдельного журнала Slot Lab.")
    parser.add_argument("file",type=Path)
    if action=="restore-backup":
        parser.add_argument("--db","--data",type=Path,required=True)
    parsed=parser.parse_args(args)
    try:
        state=decode_backup(read_backup(parsed.file))
        if action=="restore-backup":
            with LocalFile(parsed.db) as destination:
                destination.write(encode_backup(state),only_new=True)
        print(json.dumps(inspect_summary(state),ensure_ascii=False,indent=2))
    except (StorageError,SlotError) as exc:
        print(str(exc),file=sys.stderr)
        return 1
    return 0


def main(args=None):
    raw=sys.argv[1:] if args is None else list(args)
    if raw and raw[0] in {"inspect-backup","restore-backup"}:
        return backup_command(raw[0],raw[1:])
    parser=argparse.ArgumentParser(description="Локальный помощник для выбора свободного времени Slot Lab.")
    parser.add_argument("--db","--data",type=Path,required=True)
    parser.add_argument("--port",type=int,default=8765)
    options=parser.parse_args(raw)
    if not 0<=options.port<=65535:
        parser.error("Порт должен быть целым числом от 0 до 65535.")
    try:
        store=SlotStore(options.db)
        try:
            server=LocalServer(store,options.port)
        except BaseException:
            store.close()
            raise
        with server:
            print(f"Slot Lab: http://127.0.0.1:{server.server_port}",flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    except StorageError as exc:
        print(f"Не удалось запустить: {exc}",file=sys.stderr)
        return 1
    except OSError:
        print("Не удалось открыть локальный порт. Попробуйте выбрать другой порт.",file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
