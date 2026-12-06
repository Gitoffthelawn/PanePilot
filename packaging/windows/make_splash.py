"""Startbild für Windows (v3.4.1): Programmsymbol, Name und Version – erscheint sofort nach dem Doppelklick.

Aufruf: python make_splash.py <symbol.svg> <version> <ziel.png>
"""

import sys

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPen
from PySide6.QtSvg import QSvgRenderer

app = QGuiApplication(sys.argv)
svg, version, target = sys.argv[1], sys.argv[2], sys.argv[3]
W, H = 440, 180
img = QImage(W, H, QImage.Format.Format_RGB32)
img.fill(QColor("#F4F5F7"))
p = QPainter(img)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setPen(QPen(QColor("#B8BCC4"), 1))
p.drawRect(0, 0, W - 1, H - 1)
QSvgRenderer(svg).render(p, QRectF(28, 34, 112, 112))
p.setPen(QColor("#1F2328"))
font = QFont("Segoe UI", 26)
font.setBold(True)
p.setFont(font)
p.drawText(QRectF(160, 46, W - 180, 50), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "PanePilot")
p.setFont(QFont("Segoe UI", 11))
p.setPen(QColor("#57606A"))
p.drawText(QRectF(162, 98, W - 180, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, version)
# drei Punkte als „lädt …“-Zeichen (sprachneutral)
p.setPen(Qt.PenStyle.NoPen)
for i, c in enumerate(("#3584E4", "#62A0EA", "#99C1F1")):
    p.setBrush(QColor(c))
    p.drawEllipse(QRectF(164 + i * 18, 132, 9, 9))
p.end()
img.save(target)
