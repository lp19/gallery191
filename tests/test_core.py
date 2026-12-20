import csv
import importlib.util
import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_fixture  # noqa: E402
from iphone_fotos import cli  # noqa: E402
from iphone_fotos.backup import open_backup  # noqa: E402
from iphone_fotos.exporter import export  # noqa: E402
from iphone_fotos.library import scan  # noqa: E402
from iphone_fotos.models import NONE_KEY  # noqa: E402
from iphone_fotos.thumbs import Thumbnails  # noqa: E402


class Core(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.bpath = make_fixture.make(cls.root / "bk")
        cls.backup = open_backup(cls.bpath)
        cls.lib = scan(cls.backup)

    @classmethod
    def tearDownClass(cls):
        cls.backup.close()
        cls.tmp.cleanup()

    @staticmethod
    def read_csv(out):
        with open(out / "manifesto.csv", encoding="utf-8", newline="") as f:
            return list(csv.reader(f))

    def test_scan(self):
        lib = self.lib
        self.assertEqual(len(lib.assets), 5)                      # a trashed fica de fora
        self.assertEqual(lib.stats(), (5, 1, 2))
        self.assertEqual(lib.albums[lib.find_album("Viagens/Férias")[0]].path, Path("Viagens/Férias"))
        self.assertTrue(lib.albums[lib.find_album("Viagens")[0]].is_folder)
        self.assertEqual(lib.albums[NONE_KEY].assets, [4])
        self.assertEqual(lib.assets[3].companions, ("Media/DCIM/100APPLE/IMG_0003.MOV",))
        self.assertGreater(lib.assets[3].size, lib.assets[1].size)
        self.assertFalse(lib.assets[6].available)

    def test_export_selected_album_only(self):
        out = self.root / "out1"
        sel = self.lib.pairs_for_album(self.lib.find_album("Férias")[0])
        res = export(self.backup, self.lib, sel, out)
        files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
        self.assertEqual(len(files), 3, files)                    # 2 fotos + manifesto
        self.assertTrue(all(f.startswith("Viagens/Férias/") or f == "manifesto.csv" for f in files))
        self.assertEqual(res.exported, 2)
        jpg = next(out.rglob("*IMG_0001.JPG"))
        expect = (dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=644666400)).timestamp()
        self.assertEqual(int(jpg.stat().st_mtime), int(expect))
        self.assertTrue(jpg.name.startswith("20"))

    def test_single_photo_goes_only_to_chosen_album(self):
        out = self.root / "out2"
        export(self.backup, self.lib, {(2, self.lib.find_album("Família")[0])}, out)
        names = [p.relative_to(out).as_posix() for p in out.rglob("*.HEIC")]
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].startswith("Família/"))

    def test_live_photo_hardlink_icloud_and_rerun(self):
        out = self.root / "out3"
        sel = self.lib.pairs_for_all()
        res = export(self.backup, self.lib, sel, out, hardlink=True)
        self.assertEqual(sum(1 for _ in out.rglob("*.MOV")), 1)
        heics = sorted(out.rglob("*.HEIC"))
        self.assertEqual(len(heics), 2)                           # Férias + Família
        self.assertEqual(heics[0].stat().st_ino, heics[1].stat().st_ino)
        self.assertFalse(list(out.rglob("*.part")))
        rows = self.read_csv(out)
        self.assertEqual(rows[0][0], "album")
        n_rows = len(rows)
        res2 = export(self.backup, self.lib, sel, out, hardlink=True)
        self.assertEqual(res2.already_there, res2.copies)
        self.assertEqual(len(self.read_csv(out)), n_rows)
        self.assertEqual(sum(1 for _ in out.rglob("*.MOV")), 1)   # não duplicou

    def test_thumbnails(self):
        t = Thumbnails(self.backup)
        t.clear()
        self.assertTrue(t.get(self.lib.assets[1]).startswith(b"\xff\xd8"))   # nativa
        self.assertTrue(t.get(self.lib.assets[4]).startswith(b"\xff\xd8"))   # gerada do original
        self.assertIsNone(t.get(self.lib.assets[2]))                          # HEIC sem decoder
        t.clear()

    def test_cli(self):
        self.assertEqual(cli.main(["--backup", str(self.bpath), "--listar"]), 0)
        out = self.root / "out4"
        rc = cli.main(["--backup", str(self.bpath), "--saida", str(out), "--album", "Viagens", "--sem-album"])
        self.assertEqual(rc, 0)
        self.assertTrue((out / "Viagens" / "Férias").is_dir())
        self.assertTrue((out / "Sem Album").is_dir())
        self.assertFalse((out / "Família").exists())
        self.assertEqual(cli.main(["--backup", str(self.bpath), "--saida", str(out), "--album", "Nada"]), 2)


class Quick(unittest.TestCase):
    """Fase 1: vista por USB, simulada com um AFC sobre uma pasta DCIM normal."""

    @staticmethod
    def source(mnt):
        from fake_afc import LocalAfc
        from iphone_fotos.device import AsyncLoop
        from iphone_fotos.quick import AfcSource
        return AfcSource(LocalAfc(mnt), AsyncLoop(), "UDID")

    def test_quick_scan_and_export(self):
        from iphone_fotos.quick import scan_device
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "mnt" / "DCIM" / "100APPLE"
            d.mkdir(parents=True)
            stamps = {"IMG_1.JPG": (2021, 6, 6), "IMG_2.JPG": (2021, 7, 1), "IMG_3.JPG": (2020, 12, 31)}
            for name, (y, m, day) in stamps.items():
                f = d / name
                f.write_bytes(make_fixture.jpeg((10, 20, 30)))
                ts = dt.datetime(y, m, day, 12).timestamp()
                os.utime(f, (ts, ts))
            (d / "IMG_2.MOV").write_bytes(b"x" * 50)          # Live Photo
            (d / "nota.txt").write_text("ignorar")
            src = self.source(Path(t) / "mnt")
            src.index()
            lib = scan_device(src)
            self.assertTrue(lib.quick)
            self.assertEqual(len(lib.assets), 3)              # o MOV junta-se à foto
            self.assertEqual([lib.albums[k].title for k in lib.roots], ["2021", "2020"])
            self.assertEqual(lib.albums["m2021-06"].path, Path("2021/06 - Junho"))
            live = next(a for a in lib.assets.values() if a.name == "IMG_2.JPG")
            self.assertTrue(live.is_live)
            out = Path(t) / "out"
            res = export(src, lib, lib.pairs_for_album("y2021"), out)
            self.assertEqual(res.exported, 2)
            self.assertEqual(len(list((out / "2021" / "07 - Julho").glob("*.MOV"))), 1)
            self.assertFalse((out / "2020").exists())
            jpg = next((out / "2021" / "06 - Junho").glob("*.JPG"))
            self.assertEqual(int(jpg.stat().st_mtime), int(dt.datetime(2021, 6, 6, 12).timestamp()))
            self.assertIsNotNone(Thumbnails(src).get(lib.assets[1]))
            src.close()

    def test_usb_albums_when_photos_db_is_readable(self):
        from iphone_fotos.quick import scan_usb
        with tempfile.TemporaryDirectory() as t:
            bk = open_backup(make_fixture.make(Path(t) / "bk"))
            from fake_afc import mount_from_backup
            mnt = Path(t) / "mnt"
            mount_from_backup(bk, mnt, with_photos_db=True)
            bk.close()
            src = self.source(mnt)
            src.index()
            lib = scan_usb(src)
            self.assertFalse(lib.quick)                       # álbuns reais, sem backup
            self.assertEqual(lib.stats()[2], 2)
            (mnt / "PhotoData" / "Photos.sqlite").unlink()    # iOS que não deixa: cai para ano/mês
            src2 = self.source(mnt)
            src2.index()
            self.assertTrue(scan_usb(src2).quick)
            src.close()
            src2.close()

    def test_afc_mtime_is_local_naive_datetime(self):
        """O AFC dá o mtime como datetime local sem fuso: .timestamp() (e não tzinfo=utc) dá o instante certo."""
        import asyncio
        from iphone_fotos.device import PmdAfc

        class FakeService:
            async def stat(self, path):
                return {"st_size": 5, "st_mtime": dt.datetime(2021, 6, 6, 12, 0), "st_ifmt": "S_IFREG"}
        size, mtime, isdir = asyncio.run(PmdAfc(None, FakeService(), "x").stat("DCIM/a.JPG"))
        self.assertEqual(mtime, dt.datetime(2021, 6, 6, 12, 0).timestamp())
        self.assertFalse(isdir)


class Results(unittest.TestCase):
    def test_results_tree_matches_exported_folders(self):
        from iphone_fotos.results import scan_export
        with tempfile.TemporaryDirectory() as t:
            bk = open_backup(make_fixture.make(Path(t) / "bk"))
            lib = scan(bk)
            out = Path(t) / "out"
            export(bk, lib, lib.pairs_for_all(), out)
            bk.close()
            src, rlib = scan_export(out)
            titles = sorted(a.path.as_posix() for a in rlib.albums.values() if not a.is_folder)
            self.assertEqual(titles, ["Família", "Sem Album", "Viagens/Férias"])
            self.assertEqual(len(rlib.assets), 4)             # IMG_0002 está em 2 álbuns mas é uma foto
            self.assertEqual(len(rlib.assets_in(next(k for k, a in rlib.albums.items() if a.path == Path("Família")))), 2)   # a 3.ª é só iCloud
            live = next(a for a in rlib.assets.values() if a.name.endswith("IMG_0003.JPG"))
            self.assertTrue(live.is_live)                     # o .MOV acompanha a foto
            self.assertTrue(src.file_path(live.rel).is_file())
            (out / "Sem Album").joinpath(next((out / "Sem Album").glob("*.JPG")).name).unlink()
            _, rlib2 = scan_export(out)
            self.assertEqual(len(rlib2.assets), 3)            # ficheiros apagados deixam de aparecer
            src.close()
            self.assertTrue(out.exists())                     # nunca apaga a pasta exportada


class MapCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtGui import QGuiApplication
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def test_gps_from_photos_db(self):
        with tempfile.TemporaryDirectory() as t:
            bk = open_backup(make_fixture.make(Path(t) / "bk"))
            lib = scan(bk)
            bk.close()
        located = {a.name: (round(a.lat, 2), round(a.lon, 2)) for a in lib.located()}
        self.assertEqual(located["IMG_0001.JPG"], (38.72, -9.14))
        self.assertIn("IMG_0006.JPG", located)                # só no iCloud, mas a localização está na base de dados
        self.assertNotIn("IMG_0004.JPG", located)             # -180 = sem localização
        from iphone_fotos.library import valid_gps
        self.assertEqual(valid_gps(None, None), (None, None))
        self.assertEqual(valid_gps(0, 0), (None, None))
        self.assertEqual(valid_gps(91, 10), (None, None))

    def test_projections_against_reference(self):
        """Valores de referência do PROJ (+proj=eqearth, esfera de raio 1)."""
        from iphone_fotos.gui import mapcore as mc
        for (lon, lat), (x, y) in {(0, 0): (0.0, 0.0), (180, 0): (2.70663, 0.0), (-9.14, 38.72): (-0.122773, 0.752091),
                                   (139.65, 35.68): (1.908993, 0.697673), (-46.63, -23.55): (-0.673099, -0.469973),
                                   (0, 90): (0.0, 1.317363), (-74, 40.7): (-0.981862, 0.786841)}.items():
            gx, gy = mc.equal_earth_xy(lon, lat)
            self.assertAlmostEqual(gx, x, places=5, msg=(lon, lat))
            self.assertAlmostEqual(gy, y, places=5, msg=(lon, lat))
        u, v = mc.project(0, 0)
        self.assertAlmostEqual(u, 0.5)
        self.assertAlmostEqual(v, 0.5)
        self.assertAlmostEqual(mc.project(-180, 0, "equalearth")[0], 0.0, places=6)
        self.assertAlmostEqual(mc.project(180, 0, "equalearth")[0], 1.0, places=6)

    def test_clusters_and_merge(self):
        from iphone_fotos.gui import mapcore as mc
        x1, y1 = mc.project(-9.14, 38.72)
        x2, y2 = mc.project(139.65, 35.68)
        pts = [(i, x1 + i * 1e-6, y1, i) for i in range(50)] + [(99, x2, y2, 99)]
        cl = mc.cluster_points(pts, 512.0)
        self.assertEqual(sorted(c.n for c in cl), [1, 50])
        self.assertEqual(max(cl, key=lambda c: c.n).rep, 49)                 # a mais recente
        self.assertEqual(len(mc.cluster_points(pts, 5e7)), 51)
        near = [mc.Cluster(0.5, 0.5, [1, 2, 3]), mc.Cluster(0.5 + 1e-4, 0.5, [4]), mc.Cluster(0.9, 0.5, [5])]
        merged = mc.merge_overlapping(near, mc.View(0.5, 0.5, 1000.0), 1.0)
        self.assertEqual(sorted(c.n for c in merged), [1, 4])

    def test_visited_countries_and_places(self):
        from iphone_fotos.gui import mapcore as mc
        bm = mc.basemap("mercator")
        self.assertEqual(bm.country_at(-9.14, 38.72), "Portugal")
        self.assertEqual(bm.country_at(-9.42, 38.70), "Portugal")               # Cascais, na costa
        self.assertEqual(bm.country_at(139.69, 35.68), "Japão")
        self.assertIsNone(bm.country_at(-30, 30))                               # meio do Atlântico
        self.assertEqual(bm.place_near(-9.14, 38.72), "Lisboa")
        self.assertEqual(bm.place_near(-9.20, 38.75), "Lisboa")                 # subúrbio: o maior sítio no raio
        self.assertIsNone(bm.place_near(-30, 30))
        photos = [mc.Photo(1, -9.14, 38.72, 1.6e9), mc.Photo(2, -9.15, 38.73, 1.7e9), mc.Photo(3, 139.69, 35.68, 1.65e9)]
        st = mc.compute_stats(photos)
        self.assertEqual(dict(st.countries), {"Portugal": 2, "Japão": 1})
        self.assertEqual(st.places[0], ("Lisboa", 2))
        self.assertEqual(st.years, (2020, 2023))

    def test_projection_choice_and_fit(self):
        from iphone_fotos.gui import mapcore as mc
        pt = mc.Photo(1, -9.14, 38.72, 0)
        self.assertEqual(mc.choose_projection([pt, mc.Photo(2, -8.6, 41.1, 0)]), "mercator")
        self.assertEqual(mc.choose_projection([pt, mc.Photo(2, 139.7, 35.7, 0)]), "equalearth")
        pts = mc.project_photos([pt, mc.Photo(2, -8.6, 41.1, 0)], "mercator")
        v = mc.fit_view(pts, 800, 600)
        for _pk, x, y, _t in pts:
            sx, sy = v.to_screen(x, y, 800, 600)
            self.assertTrue(0 < sx < 800 and 0 < sy < 600)
        ext = mc.basemap("equalearth").extent
        v = mc.clamp_view(mc.View(0.5, 0.0, 1000.0), 1000, 300, ext)           # não mostra além da terra
        self.assertGreaterEqual(v.cy - 300 / 1000 / 2, ext[0] - 1e-9)

    def test_poster_all_presets_and_formats(self):
        from PIL import Image
        import synth_photos
        from iphone_fotos.gui import mapcore as mc
        world = synth_photos.make()
        pt = synth_photos.make({"Lisboa"})
        small = {"A4 vertical (300 dpi)": (620, 877), "A4 horizontal (300 dpi)": (877, 620),
                 "Fundo de ecrã Full HD (1920×1080)": (800, 450), "Quadrado (3000×3000)": (600, 600)}
        for preset in mc.PRESETS:
            for fmt, size in small.items():
                for photos in (world, pt[:3], pt):
                    img = mc.render_poster(photos, size, preset, "Título", "Sub", dpi=mc.POSTER_SIZES[fmt][1])
                    self.assertEqual((img.width(), img.height()), size)
        img = mc.render_poster(world, (620, 877), "Noite", "T", "S", focus="principal", counts=False, place_names=False)
        self.assertAlmostEqual(img.dotsPerMeterX() * 0.0254, 300, delta=1)
        with tempfile.TemporaryDirectory() as t:
            self.assertTrue(img.save(str(Path(t) / "m.jpg"), "JPEG", 95))
            with Image.open(Path(t) / "m.jpg") as im:
                self.assertEqual(im.size, (620, 877))
                self.assertAlmostEqual(im.info["dpi"][0], 300, delta=1)

    def test_poster_has_no_large_empty_band(self):
        """No cartaz vertical o mapa não deixa um buraco enorme entre o painel e as estatísticas."""
        import synth_photos
        from iphone_fotos.gui import mapcore as mc
        img = mc.render_poster(synth_photos.make(), (620, 877), "Noite", "T", "S")
        bg = img.pixelColor(2, 2)
        rows_blank = [all(img.pixelColor(x, y) == bg for x in range(0, 620, 6)) for y in range(877)]
        longest = run = 0
        for b in rows_blank:
            run = run + 1 if b else 0
            longest = max(longest, run)
        self.assertLess(longest, 877 * 0.2)


class Portability(unittest.TestCase):
    def test_reserved_windows_names(self):
        from iphone_fotos.library import safe_name
        self.assertEqual(safe_name("CON"), "_CON")
        self.assertEqual(safe_name("aux.txt"), "_aux.txt")
        self.assertEqual(safe_name("Férias: 2021?"), "Férias_ 2021_")
        self.assertEqual(safe_name("fim. "), "fim")

    def test_hardlink_falls_back_to_copy(self):
        import iphone_fotos.exporter as ex
        real = os.link
        os.link = lambda *a, **k: (_ for _ in ()).throw(OSError("sem hardlinks (exFAT)"))
        try:
            with tempfile.TemporaryDirectory() as t:
                bk = open_backup(make_fixture.make(Path(t) / "bk"))
                lib = scan(bk)
                res = ex.export(bk, lib, lib.pairs_for_all(), Path(t) / "out", hardlink=True)
                bk.close()
                self.assertEqual(res.errors, [])
                self.assertEqual(len(list((Path(t) / "out").rglob("*.HEIC"))), 2)
        finally:
            os.link = real

    @unittest.skipUnless(__import__('importlib').util.find_spec('pymobiledevice3'), 'dependências completas não instaladas')
    def test_self_test(self):
        from iphone_fotos.selftest import run_self_test
        self.assertEqual(run_self_test(), 0)


if __name__ == "__main__":
    unittest.main()
