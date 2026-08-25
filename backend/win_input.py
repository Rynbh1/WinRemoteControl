"""Injection d'entrées souris et clavier au niveau du système.

Pourquoi ne pas se contenter de pyautogui
-----------------------------------------
pyautogui déplace la souris en repositionnant le curseur (SetCursorPos). Les
applications de bureau suivent le curseur, donc tout va bien — mais les jeux 3D
(GTA, Skyrim, la plupart des moteurs) ne lisent pas la position du curseur : ils
s'abonnent au *Raw Input*, c'est-à-dire aux déplacements bruts remontés par le
pilote. Repositionner le curseur ne produit aucun déplacement brut : la caméra du
jeu ne bougeait donc pas d'un pixel, ce qui donnait l'impression que l'application
« ne marchait plus » une fois le jeu lancé.

On passe donc par SendInput avec des déplacements *relatifs*, qui sont injectés dans
la file d'entrée du système et vus aussi bien par le bureau que par les jeux.

Le clavier utilise les codes de balayage (scancodes) plutôt que les codes de touche
virtuels, pour la même raison : beaucoup de moteurs de jeu lisent le scancode.

Effet de bord bienvenu : ces appels sont nettement plus légers que ceux de pyautogui,
ce qui réduit la latence du pavé tactile.
"""

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

# Constantes Win32
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000

# Boutons latéraux : « précédent » et « suivant » dans un navigateur.
XBUTTON1 = 0x0001
XBUTTON2 = 0x0002

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

WHEEL_DELTA = 120


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG),
                ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]


class _INPUTunion(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTunion)]


_INPUT_SIZE = ctypes.sizeof(INPUT)

# Le pavé tactile émet jusqu'à 60 déplacements par seconde : reconstruire les
# structures ctypes à chaque appel coûtait plus cher que l'appel système lui-même.
# On réutilise donc des tampons pré-alloués (un et deux événements), et on se contente
# d'y écrire les champs qui changent.
_buf1 = (INPUT * 1)()
_buf2 = (INPUT * 2)()
_buf4 = (INPUT * 4)()

# Signature de SendInput déclarée une fois pour toutes : sans elle, ctypes réanalyse
# les types de chaque argument à chaque appel.
user32.SendInput.argtypes = (wintypes.UINT, ctypes.c_void_p, ctypes.c_int)
user32.SendInput.restype = wintypes.UINT


def _send_buf(buf, count):
    return user32.SendInput(count, ctypes.byref(buf), _INPUT_SIZE) == count


def _fill_mouse(slot, dx=0, dy=0, data=0, flags=0):
    slot.type = INPUT_MOUSE
    mi = slot.union.mi
    mi.dx, mi.dy, mi.mouseData, mi.dwFlags, mi.time = dx, dy, data, flags, 0


def _send(*inputs):
    count = len(inputs)
    array = (INPUT * count)(*inputs)
    return user32.SendInput(count, ctypes.byref(array), _INPUT_SIZE) == count


def _mouse(dx=0, dy=0, data=0, flags=0):
    return INPUT(type=INPUT_MOUSE,
                 union=_INPUTunion(mi=MOUSEINPUT(dx, dy, data, flags, 0, None)))


def move_relative(dx, dy):
    """Déplacement relatif, vu par le bureau comme par les jeux.

    Windows applique son accélération de pointeur à ces déplacements, comme pour une
    vraie souris : un même geste parcourt plus de distance s'il est rapide. C'est
    sans conséquence pour les jeux, qui lisent les déplacements bruts et n'y sont pas
    soumis ; c'est gênant sur le bureau, où viser une case précise devient difficile.
    D'où le mode ci-dessous.
    """
    dx, dy = int(dx), int(dy)
    if dx == 0 and dy == 0:
        return True
    _fill_mouse(_buf1[0], dx=dx, dy=dy, flags=MOUSEEVENTF_MOVE)
    return _send_buf(_buf1, 1)


def move_precise(dx, dy):
    """Déplacement sans accélération : on repositionne le curseur nous-mêmes.

    Le curseur parcourt exactement la distance demandée, ce qui rend le pointage fin
    possible. En contrepartie aucun déplacement brut n'est produit : les jeux, qui
    s'abonnent au Raw Input, ne verront rien. C'est tout le compromis entre les deux
    modes, et la raison pour laquelle l'application laisse choisir.
    """
    dx, dy = int(dx), int(dy)
    if dx == 0 and dy == 0:
        return True
    pt = _POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return move_relative(dx, dy)
    return bool(user32.SetCursorPos(pt.x + dx, pt.y + dy))


_BUTTONS = {
    "left":   (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right":  (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


def click(button="left", double=False):
    down, up = _BUTTONS.get(button, _BUTTONS["left"])
    if double:
        for i, flag in enumerate((down, up, down, up)):
            _fill_mouse(_buf4[i], flags=flag)
        return _send_buf(_buf4, 4)
    _fill_mouse(_buf2[0], flags=down)
    _fill_mouse(_buf2[1], flags=up)
    return _send_buf(_buf2, 2)


def button_down(button="left"):
    down, _up = _BUTTONS.get(button, _BUTTONS["left"])
    return _send(_mouse(flags=down))


def button_up(button="left"):
    _down, up = _BUTTONS.get(button, _BUTTONS["left"])
    return _send(_mouse(flags=up))


def scroll(amount):
    """Défilement vertical. Une unité correspond à un cran de molette."""
    _fill_mouse(_buf1[0], data=int(amount * WHEEL_DELTA), flags=MOUSEEVENTF_WHEEL)
    return _send_buf(_buf1, 1)


def scroll_horizontal(amount):
    """Défilement latéral, pour les tableaux et les frises."""
    _fill_mouse(_buf1[0], data=int(amount * WHEEL_DELTA), flags=MOUSEEVENTF_HWHEEL)
    return _send_buf(_buf1, 1)


def side_button(which):
    """Bouton latéral : 'back' (précédent) ou 'forward' (suivant)."""
    data = XBUTTON2 if which == "forward" else XBUTTON1
    _fill_mouse(_buf2[0], data=data, flags=MOUSEEVENTF_XDOWN)
    _fill_mouse(_buf2[1], data=data, flags=MOUSEEVENTF_XUP)
    return _send_buf(_buf2, 2)


def set_position(x, y):
    """Positionnement absolu, pour le clic sur la recopie d'écran."""
    return bool(user32.SetCursorPos(int(x), int(y)))


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


# --------------------------------------------------------------------- clavier

# Codes de balayage du clavier (jeu de touches standard). Les jeux les lisent
# directement, contrairement aux codes de touche virtuels.
SCANCODES = {
    'escape': 0x01, 'f1': 0x3B, 'f2': 0x3C, 'f3': 0x3D, 'f4': 0x3E, 'f5': 0x3F,
    'f6': 0x40, 'f7': 0x41, 'f8': 0x42, 'f9': 0x43, 'f10': 0x44, 'f11': 0x57,
    'f12': 0x58, 'tab': 0x0F, 'space': 0x39, 'enter': 0x1C, 'backspace': 0x0E,
    'shift': 0x2A, 'ctrl': 0x1D, 'alt': 0x38,
    'a': 0x1E, 'b': 0x30, 'c': 0x2E, 'd': 0x20, 'e': 0x12, 'f': 0x21, 'g': 0x22,
    'h': 0x23, 'i': 0x17, 'j': 0x24, 'k': 0x25, 'l': 0x26, 'm': 0x32, 'n': 0x31,
    'o': 0x18, 'p': 0x19, 'q': 0x10, 'r': 0x13, 's': 0x1F, 't': 0x14, 'u': 0x16,
    'v': 0x2F, 'w': 0x11, 'x': 0x2D, 'y': 0x15, 'z': 0x2C,
    '1': 0x02, '2': 0x03, '3': 0x04, '4': 0x05, '5': 0x06,
    '6': 0x07, '7': 0x08, '8': 0x09, '9': 0x0A, '0': 0x0B,
    'shiftright': 0x36, 'capslock': 0x3A,
    'minus': 0x0C, 'equal': 0x0D, 'bracketleft': 0x1A, 'bracketright': 0x1B,
    'semicolon': 0x27, 'quote': 0x28, 'backquote': 0x29, 'backslash': 0x2B,
    'comma': 0x33, 'period': 0x34, 'slash': 0x35,
}

# Touches du pavé étendu : elles exigent l'indicateur « extended », sans quoi le
# système les confond avec celles du pavé numérique.
EXTENDED = {
    'up': 0x48, 'down': 0x50, 'left': 0x4B, 'right': 0x4D,
    'home': 0x47, 'end': 0x4F, 'pageup': 0x49, 'pagedown': 0x51,
    'insert': 0x52, 'delete': 0x53,
    'ctrlright': 0x1D, 'altright': 0x38, 'win': 0x5B, 'winright': 0x5C,
    'menu': 0x5D,
}


def _key(scan, up=False, extended=False):
    flags = KEYEVENTF_SCANCODE
    if extended:
        flags |= KEYEVENTF_EXTENDEDKEY
    if up:
        flags |= KEYEVENTF_KEYUP
    return INPUT(type=INPUT_KEYBOARD,
                 union=_INPUTunion(ki=KEYBDINPUT(0, scan, flags, 0, None)))


def _lookup(key):
    key = (key or "").lower()
    if key in EXTENDED:
        return EXTENDED[key], True
    if key in SCANCODES:
        return SCANCODES[key], False
    return None, False


def press_scancode(key):
    """Appuie puis relâche une touche via son code de balayage.

    Renvoie False si la touche n'est pas dans la table : l'appelant se rabat alors
    sur pyautogui, qui couvre les touches spéciales (multimédia, impression écran...).
    """
    scan, ext = _lookup(key)
    if scan is None:
        return False
    return _send(_key(scan, up=False, extended=ext), _key(scan, up=True, extended=ext))


def key_down(key):
    """Enfonce une touche et l'y laisse.

    Séparer l'appui du relâchement est indispensable pour un jeu : avancer se dit
    « Z maintenu », pas « Z tapoté ». C'est aussi ce qui permet de composer un
    raccourci en gardant Ctrl enfoncé pendant qu'on tape autre chose.
    """
    scan, ext = _lookup(key)
    if scan is None:
        return False
    return _send(_key(scan, up=False, extended=ext))


def key_up(key):
    scan, ext = _lookup(key)
    if scan is None:
        return False
    return _send(_key(scan, up=True, extended=ext))


def type_text(text):
    """Écrit un texte caractère par caractère, en Unicode.

    Pourquoi pas la frappe touche par touche
    ----------------------------------------
    Simuler « la touche A » suppose de savoir où se trouve le A sur la disposition
    active. pyautogui raisonne en codes de touche virtuels calés sur un clavier
    américain : sur une disposition française, ses lettres tombent à côté, et tout
    ce qui sort de l'ASCII — accents, €, emoji — est purement ignoré. C'est ce qui
    faisait disparaître les caractères spéciaux.

    KEYEVENTF_UNICODE contourne le problème : on n'envoie pas une position de
    touche mais le caractère lui-même. Windows le remet tel quel à l'application,
    quelle que soit la disposition installée. Les espaces, la ponctuation et les
    accents passent donc sans table de correspondance.
    """
    if not text:
        return True

    # Les caractères hors du plan de base (emoji) s'envoient en deux unités UTF-16 :
    # c'est le format que la file d'entrée de Windows attend.
    units = []
    for ch in text:
        code = ord(ch)
        if code > 0xFFFF:
            code -= 0x10000
            units.append(0xD800 + (code >> 10))
            units.append(0xDC00 + (code & 0x3FF))
        else:
            units.append(code)

    # Un seul appel système pour tout le texte : envoyer les frappes une par une
    # rendait la saisie visiblement saccadée sur une phrase entière.
    count = len(units) * 2
    buf = (INPUT * count)()
    for i, unit in enumerate(units):
        for j, up in enumerate((False, True)):
            slot = buf[i * 2 + j]
            slot.type = INPUT_KEYBOARD
            ki = slot.union.ki
            ki.wVk = 0
            ki.wScan = unit
            ki.dwFlags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
            ki.time = 0
    return user32.SendInput(count, ctypes.byref(buf), _INPUT_SIZE) == count


def release_all():
    """Relâche toutes les touches connues.

    Filet de sécurité : si la connexion tombe pendant qu'une touche est maintenue,
    le PC la garderait enfoncée indéfiniment — le personnage continuerait d'avancer
    tout seul. Le serveur appelle ceci à la fermeture du canal d'entrées.
    """
    for table, ext in ((SCANCODES, False), (EXTENDED, True)):
        for scan in table.values():
            _send(_key(scan, up=True, extended=ext))
    return True
