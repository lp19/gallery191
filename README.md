<p align="center">
  <img src="iphone_fotos/resources/icon.png" width="120" alt="gallery191">
</p>

<h1 align="center">gallery191</h1>

<p align="center">
  <b>Your photos, by album and across the world.</b><br>
  Browse what's on your iPhone, export only what you choose, and generate a map of your travels.<br>
  Windows · Linux
</p>

<p align="center"><b>English</b> · <a href="README.pt.md">Português</a></p>

<p align="center">
  <img src="docs/mapa-noite.png" width="780" alt="Interactive photo map">
</p>

> Every image in this README uses **made-up sample data**. The app runs entirely on your computer:
> your photos and their locations are never sent anywhere.
>
> The app itself is in Portuguese (European) for now.

## What it does

- **Look before you copy.** Plug in the iPhone and your photos show up in seconds, with thumbnails, without waiting for a backup.
- **Pick what you want:** one photo, several, a whole album, or everything. iPhone albums become folders.
- **Keeps the dates.** Every file gets the date it was taken; Live Photos bring their video along.
- **Safe export.** Re-running never duplicates, a `manifesto.csv` with SHA-256 is written, and the iPhone is never modified (read-only).
- **Browse the result by album** inside the app once the export is done.
- **Offline photo map.** Photo clusters with thumbnails, visited countries highlighted, and your most photographed places named.
- **Map image** to print (A4/A3 at 300 dpi) or use as a wallpaper (Full HD, 4K), in *Paper*, *Night* and *Minimal* styles.

<p align="center">
  <img src="docs/cartaz-noite.jpg" width="31%" alt="Poster, Night style">
  <img src="docs/cartaz-papel.jpg" width="31%" alt="Poster, Paper style">
  <img src="docs/fundo-ecra-noite.jpg" width="31%" alt="Wallpaper, Night style">
</p>

## Install

### Windows

1. Install **Apple Devices** (Microsoft Store) or **iTunes**. They provide Apple's USB service, which can't be
   bundled with the app. The gallery191 installer warns you if it's missing and offers to open the Store.
2. Download `gallery191-Setup-x.y.z.exe` from the [Releases](https://github.com/lp19/gallery191/releases) page and run it.
   It includes everything else. (Built by the [`release.yml`](.github/workflows/release.yml) workflow.)

To run from source, with [Python 3.12+](https://www.python.org/downloads/):
```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python gallery191
```

### Linux

**Ready-made:** download `gallery191-x.y.z-linux-x86_64.tar.gz` from [Releases](https://github.com/lp19/gallery191/releases), then:
```bash
sudo apt install usbmuxd                                  # Debian, Ubuntu, Kali
tar xzf gallery191-*-linux-x86_64.tar.gz && ./gallery191/gallery191
```

**From source:**
```bash
sudo apt install usbmuxd python3-venv python3-pyqt5      # Debian, Ubuntu, Kali
git clone https://github.com/lp19/gallery191.git && cd gallery191
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
./gallery191                                              # opens the GUI
```

`./gallery191` picks up the `.venv` by itself. On Fedora/Arch, install `usbmuxd` and PyQt5 with your distribution's package manager.

### First connection

Plug in the iPhone, unlock it and tap **Trust This Computer**. If the iPhone backup is password-protected
(encrypted backup), the app asks for the password only when it needs to open the backup. It's your own iTunes/Finder
backup password and cannot be recovered if you lose it.

## How it works

1. **Instant view (USB).** On connect, photos appear right away, grouped by year and month.
2. **Albums (in the background).** An incremental backup runs; when it finishes, the view switches to your real albums
   and your selection is kept.
3. **Choose.** Album tree plus thumbnail grid. Ticking an album copies its photos to that album's folder; ticking a
   photo under *All photos* copies it to every album it belongs to.
4. **Export.** Copies the selection, fixes the dates and writes `manifesto.csv`.
5. **Map.** Drag, zoom with the wheel, click a cluster to see and tick those photos. Change the look with the *Estilo*
   (style) selector. iCloud-only photos are shown greyed out and can't be exported.

## Command line

```bash
gallery191                                              # graphical interface
gallery191 --usb --listar                               # list albums straight from the iPhone
gallery191 --backup ~/iPhoneBackup/<UDID> --listar
gallery191 --saida ~/Fotos --album "Férias" --album "Viagens/Itália"
gallery191 --saida ~/Fotos                              # everything
gallery191 --help                                       # all options
```

(`--listar` = list, `--saida` = output folder, `--album` = album to export.)

## Project status

- Tested on **Linux** (Kali), with a real iPhone and with synthetic backups.
- **Windows:** the installer and workflow haven't been tested on a real Windows machine yet. Reports and fixes are welcome.
- **macOS:** should work from source (the USB service ships with the OS), but it hasn't been tested.
- gallery191 is not affiliated with Apple. iPhone and iTunes are trademarks of Apple Inc.

## Development

```bash
.venv/bin/python -I -m unittest discover -s tests       # tests
.venv/bin/python -I tests/smoke_gui.py                  # headless GUI
.venv/bin/python -I tests/smoke_gui_quick.py            # two-phase flow (simulated USB)
.venv/bin/python gallery191 --self-test                 # checks dependencies (also runs in the .exe)
pyinstaller packaging/iphone_fotos.spec                 # executable; installer: ISCC packaging/installer.iss
```

Layout: `iphone_fotos/` (code), `iphone_fotos/gui/` (interface and map), `packaging/` (PyInstaller and Inno Setup),
`tools/` (base-map and icon generation), `tests/`. The original script is in `legacy/`.

## Credits and licences

- Code: [MIT](LICENSE).
- Base map: [Natural Earth](https://www.naturalearthdata.com), public domain (`tools/build_basemap.py` regenerates it).
- Font: [Lato](https://www.latofonts.com), SIL Open Font License (`iphone_fotos/resources/fonts/OFL.txt`).
- iPhone connection: [pymobiledevice3](https://github.com/doronz88/pymobiledevice3).
