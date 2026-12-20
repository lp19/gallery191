"""Ligação ao iPhone (USB) com o pymobiledevice3: funciona em Windows, Linux e macOS, sem FUSE.

O pymobiledevice3 é assíncrono. Cada ligação tem a sua própria thread com um ciclo asyncio (`AsyncLoop`),
e o resto da aplicação usa só métodos síncronos."""
from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from .errors import Cancelled, FotosError

DEFAULT_BACKUP_ROOT = Path.home() / "iPhoneBackup"
PAIR_WAIT_SECONDS = 90
Log = Callable[[str], None]

NO_MUX_HELP = {
    "win32": ("Não consigo falar com o serviço Apple Mobile Device.\n"
              "Instala a app «Apple Devices» (Microsoft Store) ou o iTunes, liga o iPhone por cabo e tenta de novo.\n"
              "Para confirmar, no PowerShell: winget search \"Apple Devices\""),
    "darwin": "Não consigo falar com o iPhone. Liga-o por cabo, desbloqueia-o e tenta de novo.",
}.get(sys.platform, "Não consigo falar com o usbmuxd.\nInstala-o com: sudo apt install usbmuxd (e volta a ligar o cabo).")


class AsyncLoop:
    """Uma thread com um ciclo asyncio, a que se chama de forma síncrona."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._main, name="asyncio-iphone", daemon=True)
        self._thread.start()

    def _main(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def run(self, coro):
        try:
            return self.submit(coro).result()
        except FotosError:
            raise
        except Exception as e:
            raise translate_error(e) from e

    def stop(self):
        if self.loop.is_closed():
            return
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=5)
        if not self._thread.is_alive():
            self.loop.close()


def translate_error(e: BaseException) -> FotosError:
    """Erros do pymobiledevice3 -> mensagens que o utilizador percebe."""
    try:
        import pymobiledevice3.exceptions as x
    except ImportError:
        return FotosError(str(e))
    name = type(e).__name__
    if isinstance(e, x.ConnectionFailedToUsbmuxdError) or (isinstance(e, OSError) and not isinstance(e, TimeoutError)
                                                          and "usbmux" in str(e).lower()):
        return FotosError(NO_MUX_HELP)
    if isinstance(e, x.NoDeviceConnectedError):
        return FotosError("Nenhum iPhone ligado.\nLiga o cabo, desbloqueia o telemóvel e aceita "
                          "'Confiar neste computador'.")
    if isinstance(e, (x.UserDeniedPairingError,)):
        return FotosError("Recusaste 'Confiar neste computador' no iPhone. Volta a ligar e aceita.")
    if isinstance(e, (x.PairingError, x.NotTrustedError, x.NotPairedError, x.PasswordRequiredError,
                      x.PasscodeRequiredError)):
        return FotosError("O iPhone está bloqueado ou não confia neste computador.\n"
                          "Desbloqueia-o com o código e aceita 'Confiar neste computador'.")
    if isinstance(e, x.InvalidBackupPasswordError):
        return FotosError("Password do backup incorreta.")
    return FotosError(f"{name}: {e}")


async def _connect_lockdown(udid: str | None, log: Log, cancel: threading.Event | None):
    """Liga ao iPhone, esperando (até 90 s) que o utilizador toque em 'Confiar'."""
    from pymobiledevice3 import exceptions as x
    from pymobiledevice3.lockdown import create_using_usbmux
    end = time.time() + PAIR_WAIT_SECONDS
    warned = False
    while True:
        if cancel and cancel.is_set():
            raise Cancelled("Cancelado.")
        try:
            return await create_using_usbmux(serial=udid, autopair=True, pair_timeout=5)
        except (x.PairingDialogResponsePendingError, x.NotTrustedError, x.PasswordRequiredError,
                x.PasscodeRequiredError) as e:
            if time.time() > end:
                raise
            if not warned:
                log("Desbloqueia o iPhone e aceita 'Confiar neste computador'…")
                warned = True
            await asyncio.sleep(2)


async def _list_udids() -> list[str]:
    from pymobiledevice3.usbmux import list_devices
    return [d.serial for d in await list_devices() if getattr(d, "connection_type", "USB") == "USB"]


def connected_udids() -> list[str]:
    loop = AsyncLoop()
    try:
        return loop.run(_list_udids())
    finally:
        loop.stop()


def first_udid() -> str:
    udids = connected_udids()
    if not udids:
        raise FotosError("Nenhum iPhone ligado.\nLiga o cabo, desbloqueia o telemóvel e aceita "
                         "'Confiar neste computador'.")
    return udids[0]


# ---------------------------------------------------------------- AFC (fotos por USB)
class PmdAfc:
    """AFC real. Interface assíncrona mínima que `AfcSource` usa (os testes usam um equivalente local)."""

    def __init__(self, lockdown, afc, name):
        self._lockdown, self._afc, self.name = lockdown, afc, name

    @classmethod
    async def open(cls, udid, log, cancel):
        from pymobiledevice3.services.afc import AfcService
        lockdown = await _connect_lockdown(udid, log, cancel)
        afc = AfcService(lockdown)
        await afc.__aenter__()
        try:
            name = await lockdown.get_value(key="DeviceName")
        except Exception:
            name = udid or "iPhone"
        return cls(lockdown, afc, name or "iPhone")

    async def listdir(self, path: str) -> list[str]:
        return await self._afc.listdir(path)

    async def stat(self, path: str) -> tuple[int, float, bool]:
        """(tamanho, mtime em segundos desde 1970, é pasta). O mtime do AFC vem como datetime local."""
        s = await self._afc.stat(path)
        return int(s["st_size"]), s["st_mtime"].timestamp(), s.get("st_ifmt") == "S_IFDIR"

    async def exists(self, path: str) -> bool:
        return await self._afc.exists(path)

    async def pull(self, path: str, dest: str) -> None:
        await self._afc.pull(path, dest, progress_bar=False)

    async def close(self):
        try:
            await self._afc.aclose()
        finally:
            await self._lockdown.close()


# ------------------------------------------------------------------------ backup
def make_backup(backup_root: Path, log: Log, cancel: threading.Event | None = None,
                progress: Callable[[int, int, str], None] | None = None) -> Path:
    """Cria ou atualiza (incremental) o backup local e devolve a sua pasta. Mesmo formato do iTunes."""
    udid = first_udid()
    loop = AsyncLoop()

    async def go():
        from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service
        lockdown = await _connect_lockdown(udid, log, cancel)
        try:
            try:
                name = await lockdown.get_value(key="DeviceName")
            except Exception:
                name = udid
            log(f"iPhone encontrado: {name} ({udid})")
            log("A fazer backup local (o iPhone pode pedir o código). Da primeira vez demora; depois é incremental.")
            last = [-1]

            def cb(pct):
                p = int(float(pct))
                if p != last[0]:
                    last[0] = p
                    if progress:
                        progress(p, 100, "")
            service = Mobilebackup2Service(lockdown)
            # full=False: só copia o que mudou desde o último backup
            await service.backup(full=False, backup_directory=str(backup_root), progress_callback=cb)
        finally:
            await lockdown.close()

    try:
        backup_root.mkdir(parents=True, exist_ok=True)
        fut = loop.submit(go())
        while not fut.done():
            if cancel and cancel.is_set():
                fut.cancel()
                raise Cancelled("Cancelado.")
            time.sleep(0.2)
        try:
            fut.result()
        except Cancelled:
            raise
        except Exception as e:
            raise translate_error(e) from e
    finally:
        loop.stop()
    return backup_root / udid
