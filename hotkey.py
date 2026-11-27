"""Atalho global do Windows (funciona com qualquer programa em primeiro plano)."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

WM_HOTKEY = 0x0312
MODS = {"alt": 0x0001, "ctrl": 0x0002, "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000
TECLAS_ESPECIAIS = {
    "space": 0x20, "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}

user32 = ctypes.windll.user32


def _parse(atalho: str) -> tuple[int, int]:
    mods, vk = MOD_NOREPEAT, 0
    for parte in atalho.lower().replace(" ", "").split("+"):
        if parte in MODS:
            mods |= MODS[parte]
        elif parte in TECLAS_ESPECIAIS:
            vk = TECLAS_ESPECIAIS[parte]
        elif len(parte) == 1:
            vk = ord(parte.upper())
        else:
            raise ValueError(f"Tecla desconhecida no atalho: {parte}")
    if not vk:
        raise ValueError("O atalho precisa ter uma tecla além dos modificadores.")
    return mods, vk


class AtalhoGlobal(QObject, QAbstractNativeEventFilter):
    acionado = Signal()

    def __init__(self, atalho: str, ident: int = 0xA51):
        QObject.__init__(self)
        QAbstractNativeEventFilter.__init__(self)
        self.ident = ident
        self.atalho = atalho
        self.registrado = False

    def registrar(self) -> bool:
        mods, vk = _parse(self.atalho)
        self.registrado = bool(user32.RegisterHotKey(None, self.ident, mods, vk))
        return self.registrado

    def liberar(self) -> None:
        if self.registrado:
            user32.UnregisterHotKey(None, self.ident)
            self.registrado = False

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self.ident:
                self.acionado.emit()
                return True, 0
        return False, 0
