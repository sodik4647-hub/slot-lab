"""Revision-bound state and read-only local scheduling views."""
from __future__ import annotations

import copy
import json
from threading import RLock

from slot_data import SlotError,normalize_config,suggest
from slot_disk import LocalFile,StorageError,WORKSPACE_LIMIT

SCHEMA=1
MAX_REVISION=9_007_199_254_740_991
CONFIG_FIELDS=("zone","weekly","exceptions","busy")


class StaleRevision(RuntimeError):
    pass


def json_bytes(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")


def unique_keys(fields):
    result={}
    for key,value in fields:
        if key in result:
            raise ValueError("Repeated JSON key")
        result[key]=value
    return result


def no_constants(_):
    raise ValueError("Non-finite JSON number")


def parse_json(raw):
    return json.loads(raw.decode("utf-8"),object_pairs_hook=unique_keys,parse_constant=no_constants)


def encode_backup(state):
    return json_bytes(state)+b"\n"


def _revision(value):
    if type(value) is not int or not 0<=value<=MAX_REVISION:
        raise SlotError("Укажите допустимое целое число ревизии.")
    return value


def decode_backup(raw):
    if not isinstance(raw,bytes) or len(raw)>WORKSPACE_LIMIT:
        raise SlotError("Рабочий JSON превышает 2 МиБ.")
    try:
        data=parse_json(raw)
    except (ValueError,RecursionError) as exc:
        raise SlotError("Не удалось прочитать рабочий JSON в UTF-8.") from exc
    required={"schema","revision",*CONFIG_FIELDS}
    if not isinstance(data,dict) or set(data)!=required or type(data["schema"]) is not int or data["schema"]!=SCHEMA:
        raise SlotError("Формат рабочего JSON не поддерживается.")
    config=normalize_config({key:data[key] for key in CONFIG_FIELDS})
    return {"schema":SCHEMA,"revision":_revision(data["revision"]),**config}


def blank_state():
    return {"schema":SCHEMA,"revision":0,"zone":"UTC",
            "weekly":{str(key):{"openings":[],"breaks":[]} for key in range(1,8)},"exceptions":[],"busy":[]}


def inspect_summary(state):
    days=[*state["weekly"].values(),*state["exceptions"]]
    return {"schema":state["schema"],"revision":state["revision"],"zone":state["zone"],
            "openingCount":sum(len(day["openings"]) for day in days),
            "breakCount":sum(len(day["breaks"]) for day in days),
            "exceptionCount":len(state["exceptions"]),"busyCount":len(state["busy"])}


class SlotStore:
    def __init__(self,path):
        self._guard=RLock()
        self._file=LocalFile(path)
        try:
            raw=self._file.load()
            self._state=blank_state() if raw is None else decode_backup(raw)
        except SlotError as exc:
            self._file.close()
            raise StorageError("Рабочий JSON не прошёл проверку или его часовой пояс недоступен. Исходный файл не изменён.") from exc
        except BaseException:
            self._file.close()
            raise

    def close(self):
        with self._guard:
            self._file.close()

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()

    def get(self):
        with self._guard:
            return copy.deepcopy(self._state)

    def _check(self,revision):
        if _revision(revision)!=self._state["revision"]:
            raise StaleRevision("Настройки изменились. Обновите рабочее пространство и выполните действие заново.")

    def _config(self):
        return {key:self._state[key] for key in CONFIG_FIELDS}

    def put(self,revision,**incoming):
        with self._guard:
            self._check(revision)
            candidate=normalize_config(incoming)
            if candidate==self._config():
                return self.get()
            next_revision=revision+1
            if next_revision>MAX_REVISION:
                raise StorageError("Исчерпан диапазон ревизий рабочего файла.")
            state={"schema":SCHEMA,"revision":next_revision,**candidate}
            self._file.write(encode_backup(state))
            self._state=state
            return self.get()

    def preview(self,revision,**options):
        with self._guard:
            self._check(revision)
            return {"revision":revision,"suggestions":suggest(self._config(),options)}

    def shortlist(self,revision,selected,**options):
        from slot_shortlist import build_shortlist

        comparison_requested="comparisonZone" in options
        comparison_zone=options.pop("comparisonZone",None)
        with self._guard:
            self._check(revision)
            result=build_shortlist(self._config(),options,selected)
            if comparison_requested:
                from slot_comparison import compare_shortlist

                result=compare_shortlist(result,comparison_zone)
            return {"revision":revision,"shortlist":result}

    def explain_start(self,revision,**options):
        from slot_diagnosis import diagnose

        with self._guard:
            self._check(revision)
            result=diagnose(self._config(),options)
            return {"revision":revision,"diagnosis":result}

    def resolve_local_busy(self,revision,**options):
        from slot_busy import resolve_busy

        with self._guard:
            self._check(revision)
            result=resolve_busy(self._state["zone"],options)
            return {"revision":revision,"resolution":result}

    def backup(self):
        with self._guard:
            return encode_backup(self._state)
