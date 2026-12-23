from pathlib import Path

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from ... import APP_NAME, __version__
from ...infrastructure import database
from ...services import model_manager
from ..theme import theme as T
from ..widgets.controls import button, label


class Mark(QWidget):
    def __init__(self, size: int):
        super().__init__()
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        T.logo(QPainter(self), QRectF(self.rect()))


class StartPage(QWidget):
    new = Signal()
    open = Signal()
    open_path = Signal(str)
    prefs = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        left = QWidget()
        left.setObjectName("panel")
        left.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        left.setFixedWidth(400)
        l = QVBoxLayout(left)
        l.setContentsMargins(40, 44, 40, 28)
        l.setSpacing(12)
        l.addWidget(Mark(52))
        l.addSpacing(6)
        l.addWidget(label(APP_NAME, "h1"))
        l.addWidget(label("Importe a gravação bruta, escolha um perfil e receba o vídeo editado para revisar.", "dim", True))
        l.addSpacing(14)
        b = button("Novo projeto", self.new.emit, True, "plus")
        b.setMinimumHeight(42)
        l.addWidget(b)
        l.addWidget(button("Abrir projeto", self.open.emit, icon="folder"))
        l.addWidget(button("Preferências", self.prefs.emit, icon="gear"))
        l.addStretch(1)
        self.model = label("", "", True)
        l.addWidget(self.model)
        l.addWidget(label("Seus vídeos são processados neste computador e nunca são enviados.", "dim", True))
        l.addWidget(label(f"Versão {__version__}", "dim"))
        outer.addWidget(left)
        right = QVBoxLayout()
        right.setContentsMargins(40, 48, 40, 28)
        right.setSpacing(12)
        right.addWidget(label("Projetos recentes", "h2"))
        self.list = QListWidget()
        self.list.setAccessibleName("Projetos recentes")
        self.list.itemActivated.connect(lambda i: self.open_path.emit(i.data(Qt.ItemDataRole.UserRole)))
        self.list.itemClicked.connect(lambda i: self.open_path.emit(i.data(Qt.ItemDataRole.UserRole)))
        self.empty = label("Nenhum projeto ainda. Você também pode arrastar um vídeo para esta janela.", "dim", True)
        right.addWidget(self.empty)
        right.addWidget(self.list, 1)
        outer.addLayout(right, 1)
        self.refresh()

    def refresh(self):
        k = model_manager.best_installed(database.get_setting("model", "small"))
        self.model.setText(f"Transcrição pronta (modelo {k})." if k else "Transcrição ainda não instalada: o download é oferecido na primeira edição.")
        self.model.setStyleSheet(f"color: {T.OK if k else T.WARN};")
        self.list.clear()
        for path, name, media, _ in database.recents():
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, path)
            it.setData(Qt.ItemDataRole.AccessibleTextRole, name)
            it.setToolTip(path)
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(12, 8, 12, 8)
            v.setSpacing(1)
            v.addWidget(label(name, "h3"))
            v.addWidget(label(("" if Path(path).exists() else "não encontrado · ") + Path(media).name + "  ·  " + str(Path(path).parent), "dim"))
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            it.setSizeHint(w.sizeHint())
            self.list.addItem(it)
            self.list.setItemWidget(it, w)
        self.empty.setVisible(self.list.count() == 0)
