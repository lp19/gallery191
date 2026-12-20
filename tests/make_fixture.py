"""Cria um backup de iPhone sintético (não encriptado) para testes sem telemóvel."""
import hashlib
import io
import plistlib
import sqlite3
import sys
from pathlib import Path

from PIL import Image

DOMAIN = "CameraRollDomain"


def jpeg(color, size=(640, 480)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def make(root: Path) -> Path:
    b = root / "00008030-TESTUDID"
    b.mkdir(parents=True)
    (b / "Manifest.plist").write_bytes(plistlib.dumps({"IsEncrypted": False}))
    (b / "Info.plist").write_bytes(plistlib.dumps({"Device Name": "iPhone de Teste"}))
    entries = []   # (relativePath, bytes)

    def put(rel, data):
        entries.append((rel, data))

    # Photos.sqlite
    db = root / "Photos.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE ZASSET (Z_PK INTEGER PRIMARY KEY, ZDIRECTORY TEXT, ZFILENAME TEXT, ZDATECREATED REAL, ZTRASHEDSTATE INTEGER, ZLATITUDE REAL, ZLONGITUDE REAL);
    CREATE TABLE ZGENERICALBUM (Z_PK INTEGER PRIMARY KEY, ZTITLE TEXT, ZKIND INTEGER, ZPARENTFOLDER INTEGER, ZTRASHEDSTATE INTEGER);
    CREATE TABLE Z_28ASSETS (Z_28ALBUMS INTEGER, Z_3ASSETS INTEGER);
    """)
    d = "DCIM/100APPLE"
    # 2021-06-01 10:00:00 UTC = 644666400 s desde 2001
    base = 644666400
    assets = [
        (1, "IMG_0001.JPG", base, 0), (2, "IMG_0002.HEIC", base + 3600, 0), (3, "IMG_0003.JPG", base + 7200, 0),
        (4, "IMG_0004.JPG", base + 86400, 0), (5, "IMG_0005.JPG", base + 90000, 1), (6, "IMG_0006.JPG", base + 99999, 0),
    ]
    gps = {1: (38.7223, -9.1393), 2: (38.7100, -9.1500), 3: (41.1579, -8.6291), 4: (-180.0, -180.0), 6: (35.6762, 139.6503)}
    con.executemany("INSERT INTO ZASSET VALUES (?,?,?,?,?,?,?)",
                    [(pk, d, f, t, tr, *gps.get(pk, (-180.0, -180.0))) for pk, f, t, tr in assets])
    con.executemany("INSERT INTO ZGENERICALBUM VALUES (?,?,?,?,?)", [
        (10, "Viagens", 4000, None, 0), (11, "Férias", 2, 10, 0), (12, "Família", 2, None, 0), (13, "Lixo", 2, None, 1)])
    con.executemany("INSERT INTO Z_28ASSETS VALUES (?,?)", [(11, 1), (11, 2), (12, 2), (12, 3), (12, 6), (13, 5)])
    con.commit()
    con.close()
    put("Media/PhotoData/Photos.sqlite", db.read_bytes())
    for pk, f, _, _ in assets:
        if pk == 6:
            continue                                   # só no iCloud: não está no backup
        data = b"HEICFAKE" * 100 if f.endswith(".HEIC") else jpeg((pk * 40 % 255, 120, 200 - pk * 20))
        put(f"Media/{d}/{f}", data)
    put(f"Media/{d}/IMG_0003.MOV", b"MOVFAKE" * 500)       # vídeo da Live Photo
    put("Media/PhotoData/Thumbnails/V2/DCIM/100APPLE/IMG_0001.JPG/5003.JPG", jpeg((250, 0, 0), (256, 256)))

    man = sqlite3.connect(b / "Manifest.db")
    man.execute("CREATE TABLE Files (fileID TEXT, domain TEXT, relativePath TEXT, flags INTEGER, file BLOB)")
    for rel, data in entries:
        fid = hashlib.sha1(rel.encode()).hexdigest()
        (b / fid[:2]).mkdir(exist_ok=True)
        (b / fid[:2] / fid).write_bytes(data)
        blob = plistlib.dumps({"$objects": ["$null", {"Size": len(data)}]}, fmt=plistlib.FMT_BINARY)
        man.execute("INSERT INTO Files VALUES (?,?,?,?,?)", (fid, DOMAIN, rel, 1, blob))
    man.commit()
    man.close()
    return b


if __name__ == "__main__":
    print(make(Path(sys.argv[1])))
