"""Linha de comandos."""
from __future__ import annotations

import argparse
import os
import sys
import threading
from getpass import getpass
from pathlib import Path

from . import __version__
from .backup import describe, find_backup_dir, open_backup
from .device import DEFAULT_BACKUP_ROOT, make_backup
from .errors import Cancelled, FotosError
from .exporter import export
from .library import scan
from .quick import AfcSource, scan_usb
from .models import NONE_KEY, Library, human_size


def _log(msg: str) -> None:
    if sys.stderr:
        print(msg, file=sys.stderr, flush=True)


def _print_tree(lib: Library) -> None:
    def walk(key, depth):
        a = lib.albums[key]
        if a.is_folder:
            print(f"{'  ' * depth}📁 {a.title}/")
        else:
            n = len(a.assets)
            size = human_size(sum(lib.assets[p].size for p in a.assets))
            print(f"{'  ' * depth}{a.title}  ({n} itens, {size})")
        for c in a.children:
            walk(c, depth + 1)
    for r in lib.roots:
        walk(r, 0)
    total, missing, n_albums = lib.stats()
    print(f"\n{total} itens, {n_albums} álbuns" + (f", {missing} só no iCloud" if missing else ""))


def _progress(done: int, total: int, name: str) -> None:
    if sys.stderr and sys.stderr.isatty():
        print(f"\r  {done}/{total}  {name[:40]:<40}", end="", file=sys.stderr, flush=True)


def _backup_progress(done: int, total: int, _name: str) -> None:
    if sys.stderr and sys.stderr.isatty():
        print(f"\r  backup {done}%", end="", file=sys.stderr, flush=True)


def run(args) -> int:
    password = args.password or os.environ.get("IPHONE_BACKUP_PASSWORD")
    if args.usb:                                   # sem backup: lê por USB (álbuns, se o iOS deixar)
        backup = AfcSource.connect(_log)
        _log("A listar as fotos do iPhone…")
        backup.index(_log)
    else:
        bpath = find_backup_dir(args.backup) if args.backup else make_backup(
            Path(args.pasta_backup).expanduser(), _log, progress=_backup_progress)
        info = describe(bpath)
        _log(f"Backup: {info['name']}" + (f" ({info['date']:%Y-%m-%d %H:%M})" if info["date"] else ""))
        backup = open_backup(bpath, password, lambda retry: getpass("Password do backup do iPhone: "))
    try:
        lib = scan_usb(backup, _log) if args.usb else scan(backup)
        if args.listar:
            _print_tree(lib)
            return 0
        if not args.saida:
            raise FotosError("Indica --saida, ou usa --listar para ver os álbuns.")
        if args.album or args.sem_album:
            selection = set()
            for spec in args.album or []:
                keys = lib.find_album(spec)
                if not keys:
                    raise FotosError(f"Álbum não encontrado: {spec!r} (usa --listar para ver os nomes).")
                for k in keys:
                    selection |= lib.pairs_for_album(k)
            if args.sem_album and NONE_KEY in lib.albums:
                selection |= lib.pairs_for_album(NONE_KEY)
        else:
            selection = lib.pairs_for_all()
        n, copies, size = lib.summary(selection)
        _log(f"A exportar {n} itens ({copies} cópias, {human_size(size)}) para {args.saida}")
        cancel = threading.Event()
        try:
            res = export(backup, lib, selection, args.saida, rename=not args.sem_data_no_nome,
                         hardlink=args.hardlinks, progress=_progress, cancel=cancel)
        except KeyboardInterrupt:
            raise Cancelled("Interrompido.")
        _log(f"\nConcluído: {res.exported} itens, {res.copies} ficheiros em {res.out}")
        if res.already_there:
            _log(f"  {res.already_there} já existiam e foram mantidos.")
        if res.skipped_icloud:
            _log(f"  Atenção: {res.skipped_icloud} itens só estão no iCloud, não existem no iPhone.")
        for e in res.errors:
            _log(f"  Erro: {e}")
        return 1 if res.errors else 0
    finally:
        backup.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="gallery191",
        description="Explora e exporta as fotos do iPhone por álbum, preservando as datas. "
                    "Sem argumentos abre a interface gráfica.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    ap.add_argument("--saida", help="pasta de destino")
    ap.add_argument("--backup", help="usar um backup existente em vez de fazer um novo")
    ap.add_argument("--pasta-backup", default=str(DEFAULT_BACKUP_ROOT), help="onde guardar o backup novo")
    ap.add_argument("--password", help="password do backup (ou variável IPHONE_BACKUP_PASSWORD; sem isto é pedida)")
    ap.add_argument("--usb", action="store_true",
                    help="ler direto do iPhone por USB, sem backup (álbuns só se o iOS o permitir; senão por ano/mês)")
    ap.add_argument("--listar", action="store_true", help="mostra os álbuns e sai")
    ap.add_argument("--album", action="append", metavar="NOME",
                    help="exporta só este álbum ou pasta (título ou 'Pasta/Álbum'); repetível")
    ap.add_argument("--sem-album", action="store_true", help="inclui as fotos que não estão em nenhum álbum")
    ap.add_argument("--sem-data-no-nome", action="store_true", help="não pôr a data no nome do ficheiro")
    ap.add_argument("--hardlinks", action="store_true", help="hardlinks para fotos em vários álbuns")
    ap.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.self_test:
        from .selftest import run_self_test
        return run_self_test()
    if not (args.saida or args.listar):
        from .gui import run_gui
        return run_gui(args.backup)
    try:
        return run(args)
    except Cancelled as e:
        _log(str(e))
        return 130
    except FotosError as e:
        _log(f"Erro: {e}")
        return 2
