"""Оконное приложение Яндекс Музыка → Discord для macOS."""
import asyncio
import json
import os
import tempfile
import shutil
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QUrl, QCoreApplication, QLibraryInfo, QLockFile, QStandardPaths
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap, QPainter, QPen, QColor, QAction, QKeySequence
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QComboBox, QLineEdit, QProgressBar,
    QCheckBox, QMessageBox, QFrame, QSystemTrayIcon, QMenu)
from backend import read_track, timed_presence
from cli import ROOT
from settings import DEFAULT_CLIENT_ID

class Worker(QThread):
    track = Signal(object)
    message = Signal(str)
    def __init__(self, client_id, browser, display=0):
        super().__init__()
        self.client_id, self.browser = client_id, browser
        self.display = display
        self.stop_event = threading.Event()

    def run(self):
        from pypresence import Presence
        from pypresence.types import ActivityType, StatusDisplayType
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        rpc = None
        last_key = None
        last_send = 0
        try:
            while not self.stop_event.is_set():
                try:
                    track = read_track(self.browser)
                    self.track.emit(track)
                    if rpc is None:
                        rpc = Presence(self.client_id, loop=loop)
                        rpc.connect()
                        last_key = object()
                    data = timed_presence(track)
                    # Отправляем не чаще раза в 15 с; таймер Discord двигается сам.
                    key = json.dumps(data, sort_keys=True)
                    if key != last_key and time.monotonic()-last_send >= 15:
                        if data:
                            rpc.update(activity_type=ActivityType.LISTENING, status_display_type=StatusDisplayType(self.display), **data)
                        else:
                            rpc.clear()
                        last_key, last_send = key, time.monotonic()
                    self.message.emit('Discord подключён • ' + ((track or {}).get('diagnostic') or ('Слушаешь музыку' if data else 'Ожидание воспроизведения')))
                except Exception as exc:
                    kind = type(exc).__name__
                    if kind == 'TimeoutExpired':
                        self.message.emit('Браузер не ответил. Проверь разрешения Автоматизации macOS и JavaScript из событий Apple.')
                    else:
                        self.message.emit(f'Нет соединения ({kind}). Проверь Discord и браузер.')
                    self.track.emit(None)
                    if rpc:
                        try: rpc.clear()
                        except Exception: pass
                        try: rpc.close()
                        except Exception: pass
                        rpc = None
                self.stop_event.wait(5)
        finally:
            if rpc:
                try: rpc.clear()
                except Exception: pass
                try: rpc.close()
                except Exception: pass
            if not loop.is_closed(): loop.close()


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Яндекс Музыка · Discord RPC')
        self.resize(720, 730)
        self.quit_action = QAction('Завершить', self)
        self.quit_action.setShortcut(QKeySequence('Meta+Q'))
        self.quit_action.setShortcutContext(Qt.ApplicationShortcut)
        self.quit_action.setMenuRole(QAction.QuitRole)
        self.quit_action.triggered.connect(self.quit_app)
        self.addAction(self.quit_action)
        self.menuBar().addMenu('Приложение').addAction(self.quit_action)
        self.worker = None
        self.closing = False
        self.quitting = False
        self.current = None
        self.received = 0
        self.cover_url = ''
        self.network = QNetworkAccessManager(self)
        self.config_path = ROOT / 'config.json'
        try: self.config = json.loads(self.config_path.read_text())
        except (ValueError, OSError): self.config = {}
        if not isinstance(self.config, dict): self.config = {}
        body = QWidget(); self.setCentralWidget(body)
        layout = QVBoxLayout(body); layout.setContentsMargins(30, 26, 30, 26); layout.setSpacing(14)
        heading = QLabel('Яндекс Музыка <span style="color:#aaa">→ Discord</span>')
        heading.setObjectName('heading'); layout.addWidget(heading)
        layout.addWidget(QLabel('Твоя музыка — в твоём профиле'))
        card = QFrame(); card.setObjectName('card'); row = QHBoxLayout(card)
        self.cover = QLabel('♫'); self.cover.setFixedSize(150,150); self.cover.setAlignment(Qt.AlignCenter)
        self.cover.setObjectName('cover'); row.addWidget(self.cover)
        column = QVBoxLayout(); row.addLayout(column)
        self.title = QLabel('Включи любимую песню'); self.title.setWordWrap(True); self.title.setObjectName('title')
        self.artist = QLabel('Подключи Discord, чтобы начать'); self.artist.setWordWrap(True)
        self.progress = QProgressBar(); self.progress.setTextVisible(False); self.progress.setRange(0,1000)
        self.clock = QLabel('0:00 / 0:00')
        for w in (self.title, self.artist, self.progress, self.clock): column.addWidget(w)
        layout.addWidget(card)
        layout.addWidget(QLabel('Как отображать статус «Слушает»'))
        self.display = QComboBox()
        self.display.addItems(['Название приложения', 'Имя исполнителя', 'Название песни'])
        self.display.setCurrentIndex(int(self.config.get('display', 2)))
        layout.addWidget(self.display)
        self.hide_button = QPushButton('Свернуть окно (вернуть через Dock)')
        self.hide_button.clicked.connect(self.hide_to_tray)
        layout.addWidget(self.hide_button)
        layout.addWidget(QLabel('Источник музыки'))
        self.browser = QComboBox(); self.browser.addItems(['Google Chrome', 'Safari'])
        self.browser.setCurrentText(self.config.get('browser', 'Google Chrome')); layout.addWidget(self.browser)
        layout.addWidget(QLabel('Discord · Яндекс Музыка RPC'))
        self.status = QLabel('Готов к подключению'); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.connect_button = QPushButton('Подключить Discord'); self.connect_button.setObjectName('primary')
        layout.addWidget(self.connect_button); self.connect_button.clicked.connect(self.toggle)
        note = QLabel('Работает только с вкладками Яндекс Музыки в Chrome или Safari.\nПозиция передаётся в Discord; вид таймера зависит от версии Discord.')
        note.setWordWrap(True); layout.addWidget(note)
        # Маленькая контрастная иконка без зависимости от загрузчика изображений Qt.
        icon = QPixmap(44, 44); icon.fill(Qt.transparent)
        painter = QPainter(icon); painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#ffce45'), 5, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(18, 29, 18, 10); painter.drawLine(18, 10, 33, 6)
        painter.drawLine(33, 6, 33, 25)
        painter.setBrush(QColor('#ffce45')); painter.setPen(Qt.NoPen)
        painter.drawEllipse(7, 25, 12, 10); painter.drawEllipse(22, 21, 12, 10)
        painter.end()
        self.tray = QSystemTrayIcon(QIcon(icon), self)
        self.tray.setToolTip('Яндекс Музыка RPC')
        menu = QMenu(self)
        menu.addAction('Открыть настройки', self.show_window)
        menu.addAction('Подключить / отключить', self.toggle)
        menu.addSeparator(); menu.addAction('Завершить', self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.show_window() if reason == QSystemTrayIcon.Trigger else None)
        self.tray.show()
        self.timer = QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(500)
        self.setStyleSheet('''
            QWidget {background:#17171c;color:#ededf3;font-family:"Helvetica Neue";font-size:14px;}
            QLabel#heading {font-size:27px;font-weight:700;} QLabel#title {font-size:21px;font-weight:700;}
            QFrame#card {background:#24242d;border-radius:18px;padding:12px;}
            QFrame#card QLabel {background:transparent;} QLabel#cover {background:#36303f;border-radius:12px;font-size:60px;color:#ffdc60;}
            QLineEdit,QComboBox {background:#292932;border:1px solid #41414c;border-radius:8px;padding:10px;}
            QPushButton {background:#30303b;border:0;border-radius:9px;padding:11px;} QPushButton:hover {background:#444452;}
            QPushButton#primary {background:#ffda59;color:#181818;font-weight:700;} QPushButton:disabled {color:#777;}
            QProgressBar {background:#42424c;border:0;border-radius:3px;max-height:6px;} QProgressBar::chunk {background:#ffda59;border-radius:3px;}
        ''')

    def toggle(self):
        if self.worker:
            self.status.setText('Отключение…'); self.worker.stop_event.set()
            self.connect_button.setEnabled(False)
            return
        client_id = DEFAULT_CLIENT_ID
        self.config = dict(browser=self.browser.currentText(), display=self.display.currentIndex())
        self.config_path.write_text(json.dumps(self.config, ensure_ascii=False, indent=2))
        self.worker = Worker(client_id, self.browser.currentText(), self.display.currentIndex())
        self.worker.track.connect(self.show_track); self.worker.message.connect(self.status.setText)
        self.worker.finished.connect(self.stopped)
        self.worker.start()
        self.connect_button.setText('Отключить')
        for w in (self.browser,self.display): w.setEnabled(False)

    def stopped(self):
        self.worker.deleteLater(); self.worker = None
        self.connect_button.setEnabled(True); self.connect_button.setText('Подключить Discord')
        for w in (self.browser,self.display): w.setEnabled(True)
        self.status.setText('Отключено'); self.show_track(None)
        if self.closing: self.quit_app()

    def show_track(self, track):
        self.current = track; self.received = time.monotonic()
        self.title.setText((track or {}).get('title') or 'Включи любимую песню')
        self.artist.setText((track or {}).get('artist') or 'Ожидание воспроизведения')
        url = (track or {}).get('cover','')
        if url != self.cover_url:
            self.cover_url = url; self.cover.clear(); self.cover.setText('♫')
            if url.startswith('https://'):
                reply = self.network.get(QNetworkRequest(QUrl(url)))
                reply.finished.connect(lambda r=reply,u=url:self.loaded_cover(r,u))
        self.tick()

    def loaded_cover(self, reply, url):
        if url == self.cover_url:
            pixmap = QPixmap()
            if pixmap.loadFromData(reply.readAll()):
                self.cover.setPixmap(pixmap.scaled(150,150,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        reply.deleteLater()

    def tick(self):
        track = self.current or {}
        duration = float(track.get('duration') or 0)
        position = float(track.get('position') or 0)
        if track.get('playing'): position += time.monotonic()-self.received
        position = min(position,duration) if duration else 0
        self.progress.setValue(int(position/duration*1000) if duration else 0)
        def fmt(n): return f'{int(n)//60}:{int(n)%60:02}'
        self.clock.setText(f'{fmt(position)} / {fmt(duration)}' + (' · Пауза' if track and not track.get('playing') else ''))

    def show_window(self):
        self.showNormal(); self.raise_(); self.activateWindow()

    def hide_to_tray(self):
        # Сворачивание сохраняет путь возврата через Dock даже при скрытой панели меню.
        self.showMinimized()

    def quit_app(self):
        self.quitting = True
        if self.worker:
            self.closing = True
            self.worker.stop_event.set()
            self.status.setText('Завершаю подключения…')
            return
        self.tray.hide(); QApplication.instance().quit()

    def closeEvent(self, event):
        if self.quitting and not self.worker: event.accept()
        else: self.hide_to_tray(); event.ignore()


def main():
    plugins = QLibraryInfo.path(QLibraryInfo.PluginsPath)
    os.environ['QT_PLUGIN_PATH'] = plugins
    # Отдельный каталог исключает повторяющийся сбой поиска плагинов Qt на этом Mac.
    platform_dir = tempfile.TemporaryDirectory(prefix='music-rpc-qt-')
    runtime_plugins = Path(platform_dir.name)
    for category in ('platforms', 'tls', 'imageformats'):
        destination = runtime_plugins / category
        destination.mkdir()
        for plugin in (Path(plugins) / category).glob('*.dylib'):
            shutil.copyfile(plugin, destination / plugin.name)
    os.environ['QT_PLUGIN_PATH'] = platform_dir.name
    os.environ['QT_QPA_PLATFORM_PLUGIN_PATH'] = str(runtime_plugins / 'platforms')
    os.environ['QT_QPA_PLATFORM'] = 'cocoa'
    QCoreApplication.setLibraryPaths([platform_dir.name, plugins])
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName('Яндекс Музыка RPC')
    if (ROOT / 'avatar.png').exists():
        app.setWindowIcon(QIcon(str(ROOT / 'avatar.png')))
    # Повторный запуск ярлыка возвращает уже существующее окно.
    socket_name = 'local.music.discord.rpc.' + str(os.getuid())
    probe = QLocalSocket()
    probe.connectToServer(socket_name)
    if probe.waitForConnected(700):
        probe.write(b'show'); probe.waitForBytesWritten(700); probe.disconnectFromServer()
        platform_dir.cleanup(); return 0
    lock = QLockFile(str(ROOT / '.instance.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(1000):
        QMessageBox.information(None, 'Музыка RPC', 'Программа уже запускается. Попробуй открыть её ещё раз через несколько секунд.')
        platform_dir.cleanup(); return 0
    QLocalServer.removeServer(socket_name)
    server = QLocalServer()
    window = Window()
    def reopen():
        connection = server.nextPendingConnection()
        if connection:
            connection.close(); connection.deleteLater()
        window.show_window()
    server.newConnection.connect(reopen)
    server.listen(socket_name)
    app.applicationStateChanged.connect(lambda state: window.show_window() if state == Qt.ApplicationActive and (window.isMinimized() or not window.isVisible()) else None)
    window.show(); window.raise_(); window.activateWindow()
    result = app.exec()
    server.close()
    lock.unlock()
    platform_dir.cleanup()
    return result


if __name__ == '__main__':
    raise SystemExit(main())
