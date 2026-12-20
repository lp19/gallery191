def run_gui(backup_path=None) -> int:
    try:
        from .main_window import run
    except ImportError as e:
        if "PyQt5" in str(e):
            print("Falta o PyQt5: sudo apt install python3-pyqt5   (ou: pip install PyQt5)")
            return 2
        raise
    return run(backup_path)
