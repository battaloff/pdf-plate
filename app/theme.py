"""Вид программы: светлая и тёмная тема в духе Acrobat, значки."""
import os
from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from marks import ASSETS

DARK = dict(bar='#323232', panel='#3a3a3a', canvas='#232323', field='#2a2a2a', border='#505050', button='#4a4a4a', hover='#5a5a5a',
            press='#666666', text='#ebebeb', muted='#b4b4b4', off='#858585', accent='#1473e6', accent2='#378ef0', ok='#5fcf9a',
            bad='#ff8f80', warn='#efbf6a', select='#2b4d78')
LIGHT = dict(bar='#fafafa', panel='#f2f2f2', canvas='#c8c8c8', field='#ffffff', border='#cfcfcf', button='#ffffff', hover='#e6e6e6',
             press='#d6d6d6', text='#2c2c2c', muted='#626262', off='#9a9a9a', accent='#1473e6', accent2='#0d66d0', ok='#0f6e4f',
             bad='#bb121a', warn='#7a4f00', select='#cfe3fb')
now = dict(DARK)

ICONS = {
    'open': 'M2.5 15.5v-11h5l1.5 2h7v2.5M2.5 15.5l2.5-6.5h13l-2.5 6.5z',
    'save': 'M3 3h11l3 3v11H3zM6 3v5h7V3M6 17v-6h8v6',
    'files': 'M7 2.5h7l3 3v9H7zM4 5.5v12h9',
    'undo': 'M7 4L3 8l4 4M3 8h8.5a4.5 4.5 0 0 1 0 9H8',
    'redo': 'M13 4l4 4-4 4M17 8H8.500a4.500 4.500 0 0 0 0 9H12',
    'prev': 'M10 16V4M5 9l5-5 5 5',
    'next': 'M10 4v12M5 11l5 5 5-5',
    'minus': 'M10 2.500a7.500 7.500 0 1 0 0 15a7.500 7.500 0 1 0 0-15M6.500 10h7',
    'plus': 'M10 2.500a7.500 7.500 0 1 0 0 15a7.500 7.500 0 1 0 0-15M6.500 10h7M10 6.500v7',
    'fit': 'M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4M6.500 7h7v6h-7z',
    'marks': 'M2.500 4h15v12h-15zM2.500 12.500h15M6 12.500V16M9 12.500V16M12 12.500V16M15 12.500V16',
    'plates': 'M10 2.500l7.500 4-7.500 4-7.500-4zM2.500 10l7.500 4 7.500-4M2.500 13.500l7.500 4 7.500-4',
    'gear': 'M3 6h7M14 6h3M12 4a2 2 0 1 0 0 4a2 2 0 1 0 0-4M3 14h3M10 14h7M8 12a2 2 0 1 0 0 4a2 2 0 1 0 0-4',
}


def icon(name):
    ic = QIcon()
    for mode, c in ((QIcon.Mode.Normal, now['text']), (QIcon.Mode.Disabled, now['off'])):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><path d="{ICONS[name]}" fill="none" stroke="{c}" '
               'stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>')
        for px in (20, 40):
            pm = QPixmap(px, px)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, px, px))
            p.end()
            ic.addPixmap(pm, mode)
    return ic


QSS = '''
QMainWindow, QDialog, QMessageBox { background: %(panel)s; }
QMenuBar, QToolBar, QStatusBar { background: %(bar)s; color: %(text)s; }
QMenuBar::item { padding: 4px 9px; background: transparent; }
QMenuBar::item:selected { background: %(hover)s; }
QToolBar { border: 0; border-bottom: 1px solid %(border)s; padding: 4px 8px; spacing: 3px; }
QToolBar::separator { width: 1px; background: %(border)s; margin: 4px 6px; }
QToolBar QToolButton { padding: 5px 7px; border-radius: 4px; color: %(text)s; }
QToolBar QToolButton:hover { background: %(hover)s; }
QToolBar QToolButton:checked { background: %(select)s; }
QToolBar QToolButton:pressed { background: %(press)s; }
QToolBar QToolButton:disabled { color: %(off)s; }
QStatusBar { border-top: 1px solid %(border)s; }
QSplitter::handle { background: %(border)s; }
QWidget#side { background: %(panel)s; }
QScrollArea { background: %(panel)s; border: 0; }
QLabel#head { font-weight: 600; color: %(text)s; }
QLabel#muted { color: %(muted)s; }
QLabel#ok { color: %(ok)s; }
QLabel#bad { color: %(bad)s; }
QLabel#warn { color: %(warn)s; }
QFrame#line { background: %(border)s; border: 0; max-height: 1px; min-height: 1px; }
QPushButton { background: %(button)s; color: %(text)s; border: 1px solid %(border)s; border-radius: 4px; padding: 5px 10px; }
QPushButton:hover { background: %(hover)s; }
QPushButton:pressed { background: %(press)s; }
QPushButton:focus { border-color: %(accent2)s; }
QPushButton:disabled { color: %(off)s; background: transparent; }
QPushButton:checked { background: %(select)s; border-color: %(accent2)s; }
QPushButton#fold { background: transparent; border: 0; padding: 4px 0; text-align: left; font-weight: 600; }
QPushButton#fold:hover { color: %(accent2)s; }
QPushButton#tool { padding: 5px 6px; }
QPushButton#main { background: %(accent)s; border-color: %(accent)s; color: white; font-weight: 600; }
QPushButton#main:hover { background: #0d66d0; }
QPushButton#main:focus { border-color: %(text)s; }
QPushButton#main:disabled { background: transparent; border-color: %(border)s; color: %(off)s; }
QListWidget, QTreeWidget { background: %(field)s; border: 1px solid %(border)s; border-radius: 4px; outline: 0; }
QTreeWidget::item { padding: 2px 0; }
QTreeWidget#steps::item { padding: 4px 0; }
QTreeWidget:disabled { color: %(off)s; }
QListWidget::item { padding: 3px 2px; }
QListWidget::item:selected, QTreeWidget::item:selected { background: %(select)s; color: %(text)s; }
QListWidget#strip { border: 0; border-radius: 0; background: %(bar)s; }
QListWidget#nav { border: 0; border-right: 1px solid %(border)s; border-radius: 0; background: %(bar)s; }
QListWidget#nav::item { padding: 9px 12px; }
QLineEdit, QPlainTextEdit { background: %(field)s; color: %(text)s; border: 1px solid %(border)s; border-radius: 4px; padding: 4px 6px; }
QLineEdit:focus, QPlainTextEdit:focus { border-color: %(accent2)s; }
QComboBox { background: %(button)s; color: %(text)s; border: 1px solid %(border)s; border-radius: 4px; padding: 4px 8px; }
QComboBox:hover { background: %(hover)s; }
QComboBox:focus { border-color: %(accent2)s; }
QComboBox:disabled { background: transparent; color: %(off)s; }
QComboBox::drop-down { border: 0; width: 22px; }
QComboBox::down-arrow { image: url("%(down)s"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: %(field)s; border: 1px solid %(border)s; outline: 0; }
QScrollBar:vertical { background: transparent; width: 12px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 0; }
QScrollBar::handle { background: %(press)s; border-radius: 4px; margin: 2px; }
QScrollBar::handle:vertical { min-height: 30px; }
QScrollBar::handle:horizontal { min-width: 30px; }
QScrollBar::handle:hover { background: %(off)s; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QToolTip { background: %(field)s; color: %(text)s; border: 1px solid %(border)s; padding: 4px; }
'''


def apply(app, theme, font, size):
    """theme: system, light или dark."""
    want = {'light': Qt.ColorScheme.Light, 'dark': Qt.ColorScheme.Dark}.get(theme, Qt.ColorScheme.Unknown)
    app.styleHints().setColorScheme(want)             # заодно красит заголовок окна
    dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    now.clear()
    now.update(DARK if dark else LIGHT)
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    p = QPalette()
    for r, k in ((R.Window, 'panel'), (R.WindowText, 'text'), (R.Base, 'field'), (R.AlternateBase, 'panel'), (R.Text, 'text'),
                 (R.Button, 'button'), (R.ButtonText, 'text'), (R.ToolTipBase, 'field'), (R.ToolTipText, 'text'),
                 (R.PlaceholderText, 'off'), (R.Highlight, 'accent'), (R.Accent, 'accent'), (R.Link, 'accent2')):
        p.setColor(r, QColor(now[k]))
    p.setColor(R.HighlightedText, QColor('white'))
    for r in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(G.Disabled, r, QColor(now['off']))
    app.setPalette(p)
    app.setFont(QFont(font, size))
    app.setStyleSheet(QSS % dict(now, down=os.path.join(ASSETS, 'down.png').replace('\\', '/')))
    return dark
