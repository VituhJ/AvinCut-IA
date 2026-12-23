import logging
import sys

from . import APP_NAME, __version__
from .infrastructure.logging import setup_logging


def main() -> int:
    setup_logging("app")
    log = logging.getLogger("autocut")
    from .infrastructure.process_runner import own_process_tree
    own_process_tree()                      # nada fica rodando se a interface cair
    from PySide6.QtCore import QLibraryInfo, QLocale, QLockFile, QTimer, QTranslator
    from PySide6.QtWidgets import QApplication, QMessageBox
    from .infrastructure import database, paths
    from .services import cache
    from .ui.theme import theme
    from .ui.windows.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    QLocale.setDefault(QLocale("pt_BR"))
    tr = QTranslator(app)
    if tr.load("qtbase_pt_BR", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(tr)
    theme.apply(app)

    def hook(t, v, tb):
        log.error("erro não tratado", exc_info=(t, v, tb))
    sys.excepthook = hook

    lock = QLockFile(str(paths.data_root() / "app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(200):
        QMessageBox.information(None, APP_NAME, "O AvinCut IA já está aberto.")
        return 0
    cache.sweep_tmp()
    w = MainWindow()
    scr = app.primaryScreen().availableGeometry()
    w.resize(min(1440, scr.width() - 40), min(880, scr.height() - 60))
    if scr.width() <= 1400:
        w.showMaximized()
    else:
        w.show()
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if args:
        QTimer.singleShot(0, lambda: w.open_path(args[0]) if args[0].endswith(".autocut") else w.import_video(args[0]))
    else:
        QTimer.singleShot(100, w.recover)
    QTimer.singleShot(1200, w.check_updates)
    log.info("início %s", __version__)
    code = app.exec()
    cache.enforce_limit(database.get_setting("cache_gb", 20))
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
