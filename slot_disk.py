"""Small single-workspace durable filesystem boundary for POSIX."""
from __future__ import annotations

import fcntl
import os
from pathlib import Path
import stat
import tempfile

WORKSPACE_LIMIT = 2 * 1024 * 1024
_SAFE_READ = os.O_RDONLY | getattr(os,"O_NOFOLLOW",0) | getattr(os,"O_NONBLOCK",0)


class StorageError(RuntimeError):
    pass


def _identity(item):
    if not stat.S_ISREG(item.st_mode):
        raise StorageError("Выберите обычный локальный JSON, не ссылку и не папку.")
    return item.st_dev,item.st_ino,item.st_size,item.st_mtime_ns


def _read_stable(path):
    try:
        fd=os.open(path,_SAFE_READ)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise StorageError("Не удалось открыть выбранный локальный JSON.") from exc
    try:
        with os.fdopen(fd,"rb") as handle:
            stamp=_identity(os.fstat(handle.fileno()))
            if stamp[2]>WORKSPACE_LIMIT:
                raise StorageError("Рабочий JSON превышает 2 МиБ.")
            raw=handle.read(WORKSPACE_LIMIT+1)
            if len(raw)>WORKSPACE_LIMIT or stamp!=_identity(os.fstat(handle.fileno())):
                raise StorageError("Рабочий JSON изменился во время чтения.")
    except OSError as exc:
        raise StorageError("Не удалось прочитать выбранный JSON. Исходный файл не изменён.") from exc
    try:
        if stamp!=_identity(path.lstat()):
            raise StorageError("Рабочий JSON изменился во время чтения.")
    except OSError as exc:
        raise StorageError("Рабочий JSON больше недоступен.") from exc
    return raw,stamp


def read_backup(path):
    try:
        raw,_=_read_stable(Path(path))
        return raw
    except FileNotFoundError as exc:
        raise StorageError("Выбранная копия не найдена.") from exc


class LocalFile:
    """Hold one advisory lock while reading and replacing the named workspace."""
    def __init__(self,path):
        target=Path(path).absolute()
        if not target.parent.is_dir():
            raise StorageError("Папка рабочего файла не найдена. Сначала создайте её.")
        self.path=target.parent.resolve()/target.name
        self.lock_fd=None
        self.stamp=None
        sidecar=self.path.with_name(self.path.name+".lock")
        try:
            self.lock_fd=os.open(sidecar,os.O_RDWR|os.O_CREAT|getattr(os,"O_NOFOLLOW",0),0o600)
            _identity(os.fstat(self.lock_fd))
            fcntl.flock(self.lock_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except (OSError,StorageError) as exc:
            self.close()
            raise StorageError("Рабочий файл уже открыт другим экземпляром или недоступен.") from exc

    def close(self):
        if self.lock_fd is not None:
            os.close(self.lock_fd)
            self.lock_fd=None

    def __enter__(self):
        return self

    def __exit__(self,*_):
        self.close()

    def load(self):
        if self.lock_fd is None:
            raise StorageError("Рабочий файл закрыт.")
        if self.path.is_symlink():
            raise StorageError("Рабочий JSON не может быть ссылкой.")
        try:
            payload,self.stamp=_read_stable(self.path)
        except FileNotFoundError:
            self.stamp=None
            return None
        return payload

    def _unchanged(self):
        if self.lock_fd is None:
            raise StorageError("Рабочий файл закрыт.")
        try:
            item=self.path.lstat()
        except FileNotFoundError:
            item=None
        if (None if item is None else _identity(item))!=self.stamp:
            raise StorageError("Рабочий файл изменился на диске. Остановите приложение и проверьте копию.")
        if item is not None and (not (item.st_mode & 0o222) or not os.access(self.path,os.W_OK)):
            raise StorageError("Рабочий JSON доступен только для чтения. Откройте редактируемую копию.")

    def write(self,payload,*,only_new=False):
        if len(payload)>WORKSPACE_LIMIT:
            raise StorageError("Рабочий JSON превышает 2 МиБ.")
        if only_new and (self.path.exists() or self.path.is_symlink()):
            raise StorageError("Файл назначения уже существует. Выберите новое имя; ничего не перезаписано.")
        stage=None
        try:
            self._unchanged()
            with tempfile.NamedTemporaryFile(dir=self.path.parent,prefix=".slot-lab-",delete=False) as handle:
                stage=Path(handle.name)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
                new_stamp=_identity(os.fstat(handle.fileno()))
            self._unchanged()
            if only_new:
                try:
                    os.link(stage,self.path)
                except FileExistsError as exc:
                    raise StorageError("Файл назначения уже существует. Выберите новое имя.") from exc
            else:
                os.replace(stage,self.path)
            self.stamp=new_stamp
            self._flush_folder()
        except OSError as exc:
            raise StorageError("Не удалось записать рабочий JSON. Проверьте права и свободное место.") from exc
        finally:
            if stage is not None:
                try:
                    stage.unlink(missing_ok=True)
                except OSError:
                    pass

    def _flush_folder(self):
        try:
            folder=os.open(self.path.parent,os.O_RDONLY|getattr(os,"O_DIRECTORY",0))
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
        except OSError:
            # At this point the new name is already in place.
            pass
