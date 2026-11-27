"""Foto da tela inteira de cada monitor, para o recorte e a seleção de texto.

- Windows e Linux com X11: o próprio Qt tira a foto (instantâneo).
- Linux com Wayland: o Wayland não deixa um app fotografar a tela. Usa o portal do
  sistema (xdg-desktop-portal, o mesmo das ferramentas de captura; na primeira vez o
  sistema pergunta se pode) e, se não der, grim, spectacle ou gnome-screenshot.
"""
from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import tempfile
import urllib.parse

from PySide6.QtCore import QRect
from PySide6.QtGui import QImage, QPixmap

from hotkey import sessao_wayland


class ErroCaptura(RuntimeError):
    pass


def fotos(telas: list) -> dict:
    """{QScreen: QPixmap} com a foto de cada monitor."""
    if not sessao_wayland():
        return {t: t.grabWindow(0) for t in telas}
    img = _foto_wayland()
    if img is None or img.isNull():
        raise ErroCaptura("não consegui fotografar a tela (Wayland). Instale o "
                          "xdg-desktop-portal do seu ambiente gráfico, ou o grim / gnome-screenshot, "
                          "ou entre na sessão \"Xorg\" na tela de login.")
    # a foto vem com todos os monitores juntos: recorta o pedaço de cada um
    total = QRect()
    for t in telas:
        total = total.united(t.geometry())
    fx, fy = img.width() / total.width(), img.height() / total.height()
    saida = {}
    for t in telas:
        g = t.geometry().translated(-total.topLeft())
        r = QRect(round(g.x() * fx), round(g.y() * fy), round(g.width() * fx), round(g.height() * fy))
        pm = QPixmap.fromImage(img.copy(r))
        pm.setDevicePixelRatio(pm.width() / max(1, t.geometry().width()))
        saida[t] = pm
    return saida


def _foto_wayland() -> QImage | None:
    for metodo in (_portal, _ferramenta):
        try:
            caminho = metodo()
        except Exception:  # noqa: BLE001
            caminho = None
        if caminho and os.path.exists(caminho):
            img = QImage(caminho)
            try:
                os.remove(caminho)   # a foto foi tirada só para o recorte; não fica guardada
            except OSError:
                pass
            if not img.isNull():
                return img
    return None


def _portal() -> str | None:
    """Pede a foto ao xdg-desktop-portal (GNOME, KDE, wlroots...). Devolve o arquivo salvo."""
    from jeepney import DBusAddress, new_method_call
    from jeepney.bus_messages import MatchRule, message_bus
    from jeepney.io.blocking import Proxy, open_dbus_connection

    portal = DBusAddress("/org/freedesktop/portal/desktop", bus_name="org.freedesktop.portal.Desktop",
                         interface="org.freedesktop.portal.Screenshot")
    with open_dbus_connection(bus="SESSION") as conn:
        token = "explicador" + secrets.token_hex(4)
        remetente = conn.unique_name[1:].replace(".", "_")
        pedido = f"/org/freedesktop/portal/desktop/request/{remetente}/{token}"
        regra = MatchRule(type="signal", interface="org.freedesktop.portal.Request",
                          member="Response", path=pedido)
        Proxy(message_bus, conn).AddMatch(regra)
        with conn.filter(regra) as respostas:
            conn.send_and_get_reply(new_method_call(
                portal, "Screenshot", "sa{sv}",
                ("", {"handle_token": ("s", token), "interactive": ("b", False)})))
            msg = conn.recv_until_filtered(respostas, timeout=60)
    codigo, resultado = msg.body
    if codigo != 0 or "uri" not in resultado:
        return None
    return urllib.parse.unquote(urllib.parse.urlparse(resultado["uri"][1]).path)


def _ferramenta() -> str | None:
    """Plano B: programas de captura de tela comuns no Linux."""
    fd, arq = tempfile.mkstemp(suffix=".png", prefix="explicador_")
    os.close(fd)
    comandos = (["grim", arq],                                   # Sway, Hyprland (wlroots)
                ["spectacle", "-b", "-n", "-f", "-o", arq],      # KDE
                ["gnome-screenshot", "-f", arq])                 # GNOME
    for cmd in comandos:
        if shutil.which(cmd[0]):
            subprocess.run(cmd, capture_output=True, timeout=15)
            if os.path.getsize(arq) > 0:
                return arq
    os.remove(arq)
    return None
