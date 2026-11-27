"""Atalho global (funciona com qualquer programa em primeiro plano).

- Windows: RegisterHotKey.
- Linux com X11 (Xorg): XGrabKey, pelo python-xlib.
- Linux com Wayland: o sistema não deixa um app registrar atalho global. Crie atalhos do
  sistema que rodem `iniciar.sh recortar` e `iniciar.sh texto` (ver README).
"""
from __future__ import annotations

import os
import sys
import threading
import time

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

MODIFICADORES = ("ctrl", "shift", "alt", "win")


def _partes(atalho: str) -> tuple[list[str], str]:
    """'ctrl+shift+x' -> (['ctrl', 'shift'], 'x')"""
    mods, tecla = [], ""
    for parte in atalho.lower().replace(" ", "").split("+"):
        if parte in MODIFICADORES:
            mods.append(parte)
        elif tecla:
            raise ValueError(f"O atalho tem duas teclas: {atalho}")
        else:
            tecla = parte
    if not tecla:
        raise ValueError("O atalho precisa ter uma tecla além dos modificadores.")
    return mods, tecla


def sessao_wayland() -> bool:
    return sys.platform.startswith("linux") and os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"


def motivo_sem_atalho() -> str | None:
    """Por que o app não consegue registrar atalhos globais aqui (None = consegue)."""
    if sys.platform == "win32":
        return None
    if sessao_wayland():
        return "wayland"
    if not os.environ.get("DISPLAY"):
        return "sem tela X11"
    try:
        import Xlib  # noqa: F401
    except ImportError:
        return "python-xlib não instalado"
    return None


# ------------------------------------------------------------------ Windows
WM_HOTKEY = 0x0312
_MODS_WIN = {"alt": 0x0001, "ctrl": 0x0002, "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000
_TECLAS_WIN = {
    "space": 0x20, "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}


def _parse_windows(atalho: str) -> tuple[int, int]:
    mods_txt, tecla = _partes(atalho)
    mods = MOD_NOREPEAT
    for m in mods_txt:
        mods |= _MODS_WIN[m]
    if tecla in _TECLAS_WIN:
        vk = _TECLAS_WIN[tecla]
    elif len(tecla) == 1:
        vk = ord(tecla.upper())
    else:
        raise ValueError(f"Tecla desconhecida no atalho: {tecla}")
    return mods, vk


# ------------------------------------------------------------------ X11
def _keysym_x11(tecla: str) -> str:
    if tecla.startswith("f") and tecla[1:].isdigit():
        return tecla.upper()          # f11 -> F11
    return tecla                      # 'x', 'space', ...


class AtalhoGlobal(QObject, QAbstractNativeEventFilter):
    acionado = Signal()

    def __init__(self, atalho: str, ident: int = 0xA51):
        QObject.__init__(self)
        QAbstractNativeEventFilter.__init__(self)
        self.ident = ident
        self.atalho = atalho
        self.registrado = False
        self._x11 = None

    def registrar(self) -> bool:
        if sys.platform == "win32":
            import ctypes

            mods, vk = _parse_windows(self.atalho)
            self.registrado = bool(ctypes.windll.user32.RegisterHotKey(None, self.ident, mods, vk))
        elif motivo_sem_atalho() is None:
            try:
                self.registrado = self._registrar_x11()
            except Exception:  # noqa: BLE001
                self.registrado = False
        else:
            self.registrado = False
        return self.registrado

    def liberar(self) -> None:
        if not self.registrado:
            return
        self.registrado = False
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.UnregisterHotKey(None, self.ident)
        elif self._x11 is not None:
            d, raiz, codigo, mascaras = self._x11
            self._x11 = None
            try:
                for m in mascaras:
                    raiz.ungrab_key(codigo, m)
                d.flush()
                d.close()
            except Exception:  # noqa: BLE001
                pass

    # -------------------------------------------------------------- Windows
    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self.ident:
                self.acionado.emit()
                return True, 0
        return False, 0

    # -------------------------------------------------------------- X11
    def _registrar_x11(self) -> bool:
        import Xlib.threaded  # noqa: F401  (deixa o python-xlib seguro entre threads)
        from Xlib import X, XK, display

        mods, tecla = _partes(self.atalho)
        bits = {"ctrl": X.ControlMask, "shift": X.ShiftMask, "alt": X.Mod1Mask, "win": X.Mod4Mask}
        mascara = 0
        for m in mods:
            mascara |= bits[m]
        keysym = XK.string_to_keysym(_keysym_x11(tecla))
        if not keysym:
            raise ValueError(f"Tecla desconhecida no atalho: {tecla}")
        d = display.Display()
        codigo = d.keysym_to_keycode(keysym)
        if not codigo:
            d.close()
            return False
        raiz = d.screen().root
        # o atalho tem que funcionar também com Caps Lock e Num Lock ligados
        mascaras = [mascara | extra for extra in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)]
        erros = []
        for m in mascaras:
            raiz.grab_key(codigo, m, True, X.GrabModeAsync, X.GrabModeAsync,
                          onerror=lambda *e: erros.append(e))
        d.sync()
        if erros:   # outro programa já usa esse atalho
            for m in mascaras:
                raiz.ungrab_key(codigo, m)
            d.close()
            return False
        self._x11 = (d, raiz, codigo, mascaras)
        threading.Thread(target=self._ouvir_x11, args=(d, codigo, X.KeyPress), daemon=True).start()
        return True

    def _ouvir_x11(self, d, codigo, key_press) -> None:
        ultimo = 0.0
        while self._x11 is not None:
            try:
                ev = d.next_event()
            except Exception:  # noqa: BLE001  (conexão fechada ao liberar)
                return
            if ev.type == key_press and ev.detail == codigo:
                agora = time.monotonic()
                if agora - ultimo > 0.4:   # segurar a tecla repete o evento; conta uma vez só
                    self.acionado.emit()
                ultimo = agora
