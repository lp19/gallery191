#!/usr/bin/env python3
"""
iPhone Fotos - exporta as fotos do iPhone recriando os álbuns, sem perder
a data em que cada foto foi tirada.

Como funciona:
  1. Faz um backup local do iPhone com o libimobiledevice (idevicebackup2).
  2. Lê o Photos.sqlite do backup para saber a que álbuns pertence cada foto
     e a data real em que foi tirada (ZDATECREATED).
  3. Copia cada foto (e o vídeo da Live Photo, se existir) para a pasta do
     álbum. As fotos sem álbum vão para "Sem Album". Uma foto que esteja em
     vários álbuns fica em cada um deles.
  4. Acerta a data de modificação/acesso de cada cópia para a data real.
     Opcionalmente põe a data no nome do ficheiro (por omissão: sim).
  5. Gera manifesto.csv com álbum, ficheiro, caminho original, data UTC e SHA-256.

O backup nunca é alterado. Uso:
  python3 iphone_fotos.py                    -> interface gráfica
  python3 iphone_fotos.py --saida ~/Fotos    -> linha de comandos
  python3 iphone_fotos.py --saida ~/Fotos --backup ~/iPhoneBackup/<UDID>
                                             -> usa um backup já existente

Dependências (Debian/Kali):
  sudo apt install libimobiledevice-utils usbmuxd python3-tk
  pip install iphone_backup_decrypt   (só se o backup do iPhone for encriptado)
"""
import argparse
import csv
import datetime as dt
import hashlib
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from pathlib import Path

APPLE_EPOCH = dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc)
PHOTOS_DB = "Media/PhotoData/Photos.sqlite"
DOMAIN = "CameraRollDomain"
NO_ALBUM = "Sem Album"
DEFAULT_BACKUP = Path.home() / "iPhoneBackup"
KIND_USER_ALBUM = 2
KIND_FOLDER = 4000
INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class NeedPassword(Exception):
    pass


def log_default(msg):
    print(msg, flush=True)


def safe_name(s):
    s = INVALID.sub("_", s).strip().rstrip(".")
    return s or "_"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- dispositivo
def run(cmd, log):
    log("$ " + " ".join(cmd))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in p.stdout:
        line = line.rstrip()
        if line:
            log("  " + line)
    if p.wait() != 0:
        raise RuntimeError("Falhou: " + " ".join(cmd))


def make_backup(backup_root, log):
    missing = [t for t in ("idevice_id", "idevicepair", "idevicebackup2") if not shutil.which(t)]
    if missing:
        raise RuntimeError("Falta o libimobiledevice: sudo apt install libimobiledevice-utils usbmuxd")
    ids = subprocess.run(["idevice_id", "-l"], capture_output=True, text=True).stdout.split()
    if not ids:
        raise RuntimeError("Nenhum iPhone ligado. Liga o cabo, desbloqueia e aceita 'Confiar neste computador'.")
    udid = ids[0]
    log(f"iPhone encontrado: {udid}")
    try:
        run(["idevicepair", "-u", udid, "pair"], log)
    except RuntimeError:
        log("  Aceita 'Confiar' no iPhone e volta a tentar se o backup falhar.")
    backup_root.mkdir(parents=True, exist_ok=True)
    log("A fazer backup local (o iPhone pede o código). Da primeira vez demora; depois é incremental.")
    run(["idevicebackup2", "-u", udid, "backup", str(backup_root)], log)
    return backup_root / udid


# -------------------------------------------------------------------- backup
class Backup:
    """Acesso só de leitura a um backup do iPhone (encriptado ou não)."""

    def __init__(self, path, password=None, log=log_default):
        self.path = Path(path)
        self.log = log
        with open(self.path / "Manifest.plist", "rb") as f:
            self.encrypted = bool(plistlib.load(f).get("IsEncrypted"))
        self.tmp = Path(tempfile.mkdtemp(prefix="iphfotos_"))
        if self.encrypted:
            if not password:
                raise NeedPassword()
            try:
                from iphone_backup_decrypt import EncryptedBackup
            except ImportError:
                raise RuntimeError("O backup está encriptado: instala com 'pip install iphone_backup_decrypt'.")
            self.enc = EncryptedBackup(backup_directory=str(self.path), passphrase=password)
            manifest = self.tmp / "Manifest.db"
            self.enc.save_manifest_file(str(manifest))
        else:
            manifest = self.tmp / "Manifest.db"
            shutil.copyfile(self.path / "Manifest.db", manifest)
        con = sqlite3.connect(manifest)
        self.files = {rp: fid for fid, rp in con.execute(
            "SELECT fileID, relativePath FROM Files WHERE domain=? AND flags=1", (DOMAIN,))}
        con.close()

    def extract(self, rel, dest):
        if self.encrypted:
            self.enc.extract_file(relative_path=rel, domain_like=DOMAIN, output_filename=str(dest))
        else:
            fid = self.files[rel]
            shutil.copyfile(self.path / fid[:2] / fid, dest)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# ----------------------------------------------------------- Photos.sqlite
def read_library(dbfile):
    """Devolve (assets, membership).
    assets: pk -> (caminho no backup, data em segundos desde 2001-01-01 UTC)
    membership: pk do asset -> lista de pastas (Path) dos álbuns onde está."""
    con = sqlite3.connect(dbfile)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    asset_t = "ZASSET" if "ZASSET" in tables else "ZGENERICASSET"  # iOS 14+ / iOS 13-

    assets = {}
    for pk, d, f, date in con.execute(
            f"SELECT Z_PK, ZDIRECTORY, ZFILENAME, ZDATECREATED FROM {asset_t} "
            f"WHERE ZTRASHEDSTATE=0 AND ZDIRECTORY LIKE 'DCIM/%'"):
        assets[pk] = (f"Media/{d}/{f}", date)

    album_cols = {c[1] for c in con.execute("PRAGMA table_info(ZGENERICALBUM)")}
    parent_sel = "ZPARENTFOLDER" if "ZPARENTFOLDER" in album_cols else "NULL"
    albums, parent = {}, {}
    for pk, title, kind, par in con.execute(
            f"SELECT Z_PK, ZTITLE, ZKIND, {parent_sel} FROM ZGENERICALBUM WHERE ZTRASHEDSTATE=0"):
        albums[pk] = (title, kind)
        parent[pk] = par

    def album_path(pk):
        parts, seen = [], set()
        while pk and pk not in seen:      # sobe pelas pastas de álbuns do iPhone
            seen.add(pk)
            title, kind = albums.get(pk, (None, None))
            if title and kind in (KIND_USER_ALBUM, KIND_FOLDER):
                parts.append(safe_name(title))
            pk = parent.get(pk)
        return Path(*reversed(parts)) if parts else None

    # A tabela de ligação álbum<->foto muda de nome conforme a versão do iOS (Z_26ASSETS, Z_28ASSETS...)
    join = None
    for t in sorted(tables):
        if re.fullmatch(r"Z_\d+ASSETS", t):
            cols = [c[1] for c in con.execute(f"PRAGMA table_info({t})")]
            a = [c for c in cols if re.fullmatch(r"Z_\d+ALBUMS", c)]
            s = [c for c in cols if re.fullmatch(r"Z_\d+ASSETS", c)]
            if a and s:
                join = (t, a[0], s[0])
                break

    membership = {}
    if join:
        t, a, s = join
        for alb, ast in con.execute(f"SELECT {a}, {s} FROM {t}"):
            if ast in assets and albums.get(alb, (None, None))[1] == KIND_USER_ALBUM:
                p = album_path(alb)
                if p and p not in membership.get(ast, []):
                    membership.setdefault(ast, []).append(p)
    con.close()
    return assets, membership


# ---------------------------------------------------------------- exportar
def export(backup, out, rename=True, hardlink=False, log=log_default):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if PHOTOS_DB not in backup.files:
        raise RuntimeError("Photos.sqlite não encontrado no backup.")
    db = backup.tmp / "Photos.sqlite"
    backup.extract(PHOTOS_DB, db)
    for ext in ("-wal", "-shm"):  # alterações recentes podem estar no WAL
        if PHOTOS_DB + ext in backup.files:
            backup.extract(PHOTOS_DB + ext, Path(str(db) + ext))

    assets, membership = read_library(db)
    asset_paths = {v[0] for v in assets.values()}
    by_stem = {}
    for rel in backup.files:
        if rel.startswith("Media/DCIM/"):
            p = Path(rel)
            by_stem.setdefault((str(p.parent), p.stem.upper()), []).append(rel)

    n_albums = len({p for ps in membership.values() for p in ps})
    log(f"{len(assets)} fotos/vídeos na biblioteca, {n_albums} álbuns.")

    used, rows, missing, done = set(), [], 0, 0
    for pk, (rel, date) in sorted(assets.items(), key=lambda kv: kv[1][1] or 0):
        if rel not in backup.files:
            missing += 1  # normalmente: original só no iCloud ("Otimizar armazenamento")
            continue
        p = Path(rel)
        companions = [r for r in by_stem.get((str(p.parent), p.stem.upper()), [])
                      if r != rel and r not in asset_paths and Path(r).suffix.upper() in (".MOV", ".MP4")]
        when = APPLE_EPOCH + dt.timedelta(seconds=date) if date is not None else None
        targets = membership.get(pk) or [Path(NO_ALBUM)]

        for src in [rel] + companions:
            name = Path(src).name
            if rename and when:
                name = when.astimezone().strftime("%Y-%m-%d_%H-%M-%S_") + name
            first, digest = None, ""
            for folder in targets:
                base = out / folder / name
                base.parent.mkdir(parents=True, exist_ok=True)
                if base.exists() and base not in used:   # já exportado numa corrida anterior
                    used.add(base)
                    dest = base
                    if first is None:
                        first, digest = dest, sha256(dest)
                else:
                    dest = unique(base, used)
                    if first is None:
                        backup.extract(src, dest)
                        first, digest = dest, sha256(dest)
                    elif hardlink:
                        os.link(first, dest)
                    else:
                        shutil.copyfile(first, dest)
                if when:
                    ts = when.timestamp()
                    os.utime(dest, (ts, ts))
                rows.append([str(folder), dest.name, src, when.isoformat() if when else "", digest])
        done += 1
        if done % 100 == 0:
            log(f"  {done}/{len(assets)}...")

    with open(out / "manifesto.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["album", "ficheiro", "caminho_no_iphone", "data_tirada_utc", "sha256"])
        w.writerows(rows)

    log(f"Concluído: {done} itens exportados para {out}")
    if missing:
        log(f"Atenção: {missing} itens não estavam no iPhone (provavelmente só no iCloud).")


def unique(path, used):
    cand, i = path, 1
    while cand in used or cand.exists():
        cand = path.with_name(f"{path.stem}_{i}{path.suffix}")
        i += 1
    used.add(cand)
    return cand


def find_backup_dir(path):
    path = Path(path).expanduser()
    if (path / "Manifest.plist").exists():
        return path
    subs = [d for d in path.iterdir() if (d / "Manifest.plist").exists()] if path.is_dir() else []
    if len(subs) == 1:
        return subs[0]
    raise RuntimeError(f"Não encontrei um backup do iPhone em {path}")


def pipeline(out, backup_dir=None, backup_root=DEFAULT_BACKUP, password=None,
             rename=True, hardlink=False, log=log_default, ask_password=None):
    out = Path(out).expanduser()
    bpath = find_backup_dir(backup_dir) if backup_dir else make_backup(Path(backup_root).expanduser(), log)
    try:
        b = Backup(bpath, password, log)
    except NeedPassword:
        password = ask_password() if ask_password else None
        if not password:
            raise RuntimeError("O backup está encriptado: indica a password do backup.")
        b = Backup(bpath, password, log)
    try:
        export(b, out, rename=rename, hardlink=hardlink, log=log)
    finally:
        b.close()


# -------------------------------------------------------------------- GUI
def gui():
    import tkinter as tk
    from tkinter import filedialog, scrolledtext, simpledialog, ttk

    root = tk.Tk()
    root.title("iPhone Fotos")
    root.geometry("760x520")
    out = tk.StringVar(value=str(Path.home() / "Fotos_iPhone"))
    existing = tk.StringVar(value="")
    rename = tk.BooleanVar(value=True)
    hard = tk.BooleanVar(value=False)

    frm = ttk.Frame(root, padding=10)
    frm.pack(fill="both", expand=True)
    frm.columnconfigure(1, weight=1)

    ttk.Label(frm, text="Pasta de destino:").grid(row=0, column=0, sticky="w")
    ttk.Entry(frm, textvariable=out).grid(row=0, column=1, sticky="ew", padx=5)
    ttk.Button(frm, text="Escolher...",
               command=lambda: out.set(filedialog.askdirectory() or out.get())).grid(row=0, column=2)

    ttk.Label(frm, text="Backup existente (opcional):").grid(row=1, column=0, sticky="w")
    ttk.Entry(frm, textvariable=existing).grid(row=1, column=1, sticky="ew", padx=5)
    ttk.Button(frm, text="Escolher...",
               command=lambda: existing.set(filedialog.askdirectory() or existing.get())).grid(row=1, column=2)

    ttk.Checkbutton(frm, text="Pôr a data em que foi tirada no nome do ficheiro",
                    variable=rename).grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))
    ttk.Checkbutton(frm, text="Fotos em vários álbuns: hardlinks em vez de cópias (poupa espaço)",
                    variable=hard).grid(row=3, column=0, columnspan=3, sticky="w")

    box = scrolledtext.ScrolledText(frm, height=18, font=("monospace", 9))
    box.grid(row=5, column=0, columnspan=3, sticky="nsew", pady=8)
    frm.rowconfigure(5, weight=1)

    def log(m):
        root.after(0, lambda: (box.insert("end", m + "\n"), box.see("end")))

    def ask_pw():
        res, ev = {}, threading.Event()

        def f():
            res["p"] = simpledialog.askstring("Backup encriptado", "Password do backup do iPhone:",
                                              show="*", parent=root)
            ev.set()
        root.after(0, f)
        ev.wait()
        return res.get("p")

    def go():
        btn.config(state="disabled")

        def work():
            try:
                pipeline(out.get(), backup_dir=existing.get() or None, rename=rename.get(),
                         hardlink=hard.get(), log=log, ask_password=ask_pw)
            except Exception as e:
                log(f"ERRO: {e}")
            finally:
                root.after(0, lambda: btn.config(state="normal"))
        threading.Thread(target=work, daemon=True).start()

    btn = ttk.Button(frm, text="Ligar ao iPhone e exportar", command=go)
    btn.grid(row=4, column=0, columnspan=3, pady=8)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser(description="Exporta fotos do iPhone por álbum, preservando as datas.")
    ap.add_argument("--saida", help="pasta de destino (sem isto abre a interface gráfica)")
    ap.add_argument("--backup", help="usar um backup existente em vez de fazer um novo")
    ap.add_argument("--pasta-backup", default=str(DEFAULT_BACKUP), help="onde guardar o backup novo")
    ap.add_argument("--password", help="password do backup, se for encriptado")
    ap.add_argument("--sem-data-no-nome", action="store_true", help="não pôr a data no nome do ficheiro")
    ap.add_argument("--hardlinks", action="store_true", help="hardlinks para fotos em vários álbuns")
    a = ap.parse_args()
    if not a.saida:
        return gui()
    from getpass import getpass
    pipeline(a.saida, backup_dir=a.backup, backup_root=a.pasta_backup, password=a.password,
             rename=not a.sem_data_no_nome, hardlink=a.hardlinks,
             ask_password=lambda: getpass("Password do backup do iPhone: "))


if __name__ == "__main__":
    main()
