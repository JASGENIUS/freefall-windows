"""How long Freefall's own windows take to draw. With "real": on the screen, otherwise in memory at 2x."""
import os, sys, time, statistics as st
if "real" not in sys.argv: os.environ["QT_QPA_PLATFORM"]="offscreen"; os.environ["QT_SCALE_FACTOR"]="2"
from PySide6.QtCore import QRect, QEvent
from PySide6.QtWidgets import QApplication, QWidget
from freefall_win.system import desk
NOTCH="notch" in sys.argv
REAL="real" in sys.argv
if not REAL: desk.move_window=lambda *a:None
desk.animations_on=lambda:True
t0=time.perf_counter(); app=QApplication([]); 
from freefall_win.ui import theme, notch
from freefall_win.ui.hud import Hud
from freefall_win.ui.prompt_bar import PromptBar
from freefall_win.ui.listening_pill import Pills
from freefall_win.ui.agent_cursor import AgentCursor
from freefall_win.ui.settings_window import SettingsWindow
from freefall_win.ui.tray import Tray
theme.dress(app)
marks=[("app",time.perf_counter()-t0)]
def made(name,make):
    t=time.perf_counter(); it=make(); marks.append((name,time.perf_counter()-t)); return it
prompt=made("bar",PromptBar); hud=made("card",Hud); cur=made("pointer",AgentCursor); pills=made("sign",Pills); made("settings",lambda:SettingsWindow(1))
from freefall_win.ui.widgets import app_icon
made("icon",app_icon)
print("making: "+", ".join(f"{n} {1000*t:.0f} ms" for n,t in marks))
from PySide6.QtGui import QGuiApplication
if REAL:
    desk.start_up(); scr=QGuiApplication.primaryScreen(); area=scr.availableGeometry(); mid=scr.geometry().width()/2
    print("screen",scr.geometry().getRect(),"scale",scr.devicePixelRatio(),"hz",scr.refreshRate())
else: area=QRect(0,33 if NOTCH else 0,800,767); mid=400
if NOTCH and not desk.notches(): desk.notches=lambda:[(mid-92.5,0.0,185.0,32.0)]
costs={}
def watch(w,name):
    old=w.paintEvent
    def paint(e):
        t=time.perf_counter(); old(e); costs.setdefault(name,[]).append(1000*(time.perf_counter()-t))
    w.paintEvent=paint
shape=notch.Shape.shared()
grabs=[]
og=QWidget.grab
def grab(self,*a):
    t=time.perf_counter(); r=og(self,*a); grabs.append(1000*(time.perf_counter()-t)); return r
QWidget.grab=grab
class S(type(shape)): pass
def spy(cls,name):
    old=cls.paintEvent
    def paint(self,e):
        t=time.perf_counter(); old(self,e); costs.setdefault(name,[]).append(1000*(time.perf_counter()-t))
    cls.paintEvent=paint
longest=[0.0]; steps_at=[]
old_step=notch.Shape._step
def step(self,part): steps_at.append(time.perf_counter()); old_step(self,part)
notch.Shape._step=step
def run(s):
    end=time.perf_counter()+s; busy=time.process_time()
    while time.perf_counter()<end:
        t=time.perf_counter(); app.processEvents(); longest[0]=max(longest[0],1000*(time.perf_counter()-t)); time.sleep(0.0005)
    return time.process_time()-busy
def phase(name,do,s):
    costs.clear(); grabs.clear(); longest[0]=0.0; steps_at.clear(); t=time.perf_counter(); do(); d=1000*(time.perf_counter()-t); cpu=run(s)
    bits=[f"{k}: {len(v)} frames, median {st.median(v):.2f} max {max(v):.2f} ms" for k,v in costs.items()]
    gaps=[1000*(b-a) for a,b in zip(steps_at,steps_at[1:])]
    if gaps: bits.append(f"growth: {len(steps_at)} steps, gap median {st.median(gaps):.1f} max {max(gaps):.1f} ms")
    bits.append(f"longest stand-still {longest[0]:.1f} ms")
    print(f"{name:28} call {d:5.1f} ms, grabs {len(grabs)} {sum(grabs):.1f} ms, cpu {1000*cpu:.0f} ms | "+"; ".join(bits))
spy(notch.Shape,"shape"); 
from freefall_win.ui import widgets
spy(widgets.FloatingPanel,"panel"); spy(widgets.StepMarks,"marks"); spy(widgets.Chute,"chute"); spy(notch.SoundBars,"bars"); spy(AgentCursor,"pointer")
hud.set_screen(area)
parts=[]
def timed(owner,name):
    old=getattr(owner,name)
    def do(*a,**k):
        t=time.perf_counter()
        try: return old(*a,**k)
        finally: parts.append((name,1000*(time.perf_counter()-t)))
    setattr(owner,name,do)
for name in ("place","show","raise_","activateWindow"): timed(prompt,name)
for name in ("take_foreground","foreground_window","restore_foreground","hide_from_capture","set_click_through","notches"): timed(desk,name)
timed(prompt.field,"setFocus"); timed(shape,"hold"); timed(shape,"_follow"); timed(shape,"show")
def told():
    print("   "+", ".join(f"{n} {t:.1f}" for n,t in parts if t>=1)); parts.clear()
for n in range(3):
    phase(f"bar opens, {n+1}",lambda:prompt.open(area),0.5); told()
    phase("bar closes",prompt.close_bar,0.5); told()
hud._knows_how_to_stop=True
phase("working sign comes",lambda:hud.show_busy("Thinking"),0.5)
def steps():
    for n in range(20): hud.show_action("Clicking",n); hud.show_step("Click the button"); app.processEvents()
phase("20 steps shown",steps,0.3)
phase("5 s of working at rest",lambda:None,5)
def levels():
    for n in range(40): hud.show_level((n%10)/10); app.processEvents(); time.sleep(0.025)
phase("listening comes",hud.show_listening,0.5); phase("1 s of sound",levels,0.0)
phase("answer comes",lambda:hud.show_result("Done","Your downloads are sorted by date. The newest is a PDF.","done"),0.5)
phase("card goes",hud.hide,0.5)
cur.point_at(100,100); run(1.5)
def glide():
    for n in range(10): cur.point_at(100+60*(n%5),100+50*(n%3)); run(0.12)
phase("10 pointer moves",glide,1.2)
