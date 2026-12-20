"""Trabalho em segundo plano, para a interface nunca bloquear."""
import threading
import traceback

from PyQt5.QtCore import QThread, pyqtSignal

from ..errors import FotosError


class Task(QThread):
    log_line = pyqtSignal(str)
    progressed = pyqtSignal(int, int, str)
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)
    password_needed = pyqtSignal(bool)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn
        self.cancel_event = threading.Event()
        self._answered = threading.Event()
        self._password = None

    def run(self):
        try:
            result = self._fn(self)
        except FotosError as e:
            self.failed.emit(str(e))
        except Exception:
            self.log_line.emit(traceback.format_exc())
            self.failed.emit("Erro inesperado (detalhes no registo).")
        else:
            self.succeeded.emit(result)

    def log(self, msg: str) -> None:
        self.log_line.emit(msg)

    def progress(self, done: int, total: int, name: str = "") -> None:
        self.progressed.emit(done, total, name)

    def cancel(self) -> None:
        self.cancel_event.set()
        self._answered.set()

    # -- a password é pedida na thread da interface e devolvida a quem a pediu
    def ask_password(self, retry: bool):
        self._answered.clear()
        self._password = None
        self.password_needed.emit(retry)
        self._answered.wait()
        return self._password

    def provide_password(self, password):
        self._password = password
        self._answered.set()
