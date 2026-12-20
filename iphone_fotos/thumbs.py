"""Miniaturas: usa as que o iPhone já guardou no backup e, se faltarem, gera a partir do original."""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import tempfile
from pathlib import Path

from .backup import Backup
from .models import Asset
from .paths import cache_dir

THUMB_PX = 256
CACHE_ROOT = cache_dir() / "thumbs"
THUMB_PREFIX = "Media/PhotoData/Thumbnails/V2/"
IMAGE_EXT = {".JPG", ".JPEG", ".PNG", ".GIF", ".TIF", ".TIFF", ".BMP", ".WEBP", ".HEIC", ".HEIF"}
MAX_ORIGINAL = 80 << 20

try:
    from PIL import Image, ImageOps
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
except ImportError:                                        # sem Pillow só há placeholders
    Image = None


class Thumbnails:
    def __init__(self, backup: Backup):
        self.backup = backup
        self.cache = CACHE_ROOT / backup.id
        self.cache.mkdir(parents=True, exist_ok=True)
        # miniaturas do iPhone: .../V2/DCIM/100APPLE/IMG_0001.HEIC/5003.JPG
        self._native: dict[str, list[str]] = {}
        for rel in backup.files:
            if rel.startswith(THUMB_PREFIX):
                self._native.setdefault(str(Path(rel).parent), []).append(rel)

    def get(self, asset: Asset) -> bytes | None:
        """JPEG pequeno, ou None se não for possível gerar (fica o placeholder)."""
        cached = self.cache / (hashlib.sha1(asset.rel.encode()).hexdigest() + ".jpg")   # por caminho: serve a vista USB e o backup
        if cached.exists():
            return cached.read_bytes()
        if Image is None:
            return None
        data = self._from_native(asset) or self._from_original(asset)
        if data:
            cached.write_bytes(data)
        return data

    def clear(self) -> None:
        shutil.rmtree(self.cache, ignore_errors=True)
        self.cache.mkdir(parents=True, exist_ok=True)

    # -- fontes ---------------------------------------------------------------
    def _from_native(self, asset: Asset) -> bytes | None:
        rels = self._native.get(THUMB_PREFIX + asset.rel.removeprefix("Media/"))
        if not rels:
            return None
        return self._extract_and_shrink(sorted(rels)[-1])

    def _from_original(self, asset: Asset) -> bytes | None:
        if not asset.available or Path(asset.rel).suffix.upper() not in IMAGE_EXT:
            return None
        if self.backup.sizes.get(asset.rel, 0) > MAX_ORIGINAL:
            return None
        return self._extract_and_shrink(asset.rel)

    def _extract_and_shrink(self, rel: str) -> bytes | None:
        if rel not in self.backup.files:
            return None
        fd, tmp = tempfile.mkstemp(prefix="thumb_", suffix=Path(rel).suffix, dir=self.backup.tmp)
        os.close(fd)
        try:
            self.backup.extract(rel, tmp)
            with Image.open(tmp) as im:
                im.draft("RGB", (THUMB_PX * 2, THUMB_PX * 2))   # JPEG: descodifica já reduzido
                im = ImageOps.exif_transpose(im)
                im.thumbnail((THUMB_PX, THUMB_PX))
                buf = io.BytesIO()
                im.convert("RGB").save(buf, "JPEG", quality=82)
                return buf.getvalue()
        except Exception:
            return None
        finally:
            Path(tmp).unlink(missing_ok=True)
