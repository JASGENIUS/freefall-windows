"""What macOS makes of a window of Freefall's: on which desktops it is, and what it was told. Temporary."""
import ctypes, sys, time
import AppKit, objc
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QGuiApplication
from freefall_win import mac
sky = ctypes.CDLL("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight")
sky.SLSMainConnectionID.restype = ctypes.c_int
sky.SLSCopySpacesForWindows.restype = ctypes.c_void_p
me = sky.SLSMainConnectionID()
def spaces(number):
    a = AppKit.NSArray.arrayWithArray_([AppKit.NSNumber.numberWithInt_(number)])
    p = sky.SLSCopySpacesForWindows(me, 7, ctypes.c_void_p(objc.pyobjc_id(a)))
    return [int(x) for x in objc.objc_object(c_void_p=p)] if p else None
log = []
real = mac.hide_from_capture
def hide(view):
    w = mac._window(view); before = w.collectionBehavior(), w.isVisible(), w.windowNumber()
    r = real(view); log.append((before, w.collectionBehavior(), w.windowNumber())); return r
mac.hide_from_capture = hide
app = QApplication([]); mac.start_up()
from freefall_win.ui import notch, theme
from freefall_win.ui.hud import Hud
theme.dress(app)
def wait(s):
    end = time.monotonic() + s
    while time.monotonic() < end: app.processEvents(); time.sleep(0.004)
screen = QGuiApplication.primaryScreen()
if not mac.notches():
    m = screen.geometry().width() / 2; mac.notches = lambda: [(m - 92.5, 0.0, 185.0, 32.0)]
card = Hud(); card.set_screen(screen.availableGeometry()); card._knows_how_to_stop = True
def tell(when):
    for name, w in (("card", card), ("shape", notch.Shape.shared())):
        n = mac._window(int(w.winId())); print(f"{when:22} {name:6} behaviour {n.collectionBehavior():#x} level {n.level()} visible {n.isVisible()} class {n.className()} style {n.styleMask():#x} spaces {spaces(n.windowNumber())}", flush=True)
card.show_busy("Thinking"); tell("just shown"); wait(0.5); tell("after 0.5 s")
print("asked:", [(hex(b[0]), b[1], hex(a), n) for b, a, n in log])
for w in (card, notch.Shape.shared()):
    n = mac._window(int(w.winId())); n.setCollectionBehavior_(0); n.setCollectionBehavior_(mac.EVERY_SPACE)
wait(0.2); tell("told again")
for w in (card, notch.Shape.shared()):
    n = mac._window(int(w.winId())); n.orderOut_(None); n.orderFrontRegardless()
wait(0.2); tell("taken away and back")
plain = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(((500, 500), (50, 50)), 128, 2, False)
for name, bits in (("all", mac.EVERY_SPACE), ("all, no aux", 1 | 16 | 64), ("join", 1), ("join+aux", 1 | 256), ("join+stationary", 17), ("join+cycle", 65)):
    plain.orderOut_(None); plain.setCollectionBehavior_(bits); plain.setLevel_(25); plain.orderFrontRegardless(); wait(0.15)
    print(f"plain panel, {name:16} asked {bits:#x} has {plain.collectionBehavior():#x} spaces {spaces(plain.windowNumber())}")
plain.orderOut_(None)
