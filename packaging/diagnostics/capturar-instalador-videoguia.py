"""Capture the public 597 installer windows on a disposable Windows runner only."""
import ctypes, hashlib, os, re, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
import win32con, win32gui, win32ui
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

assert os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted' and sys.platform=='win32'
out=Path(sys.argv[1]).resolve();out.mkdir(parents=True,exist_ok=True)
expected='6208ce074734a8be77579a1c7d4e54d453381d01a859aeb0415e0aa9d9f16e74'
app=QApplication([])

def enumerate_windows():
    items=[]
    win32gui.EnumWindows(lambda window,_:items.append(window),None)
    return items

def wizard(executable_name):
    for wnd in enumerate_windows():
        if not win32gui.IsWindowVisible(wnd):continue
        title=win32gui.GetWindowText(wnd).casefold()
        klass=win32gui.GetClassName(wnd)
        if klass in ('TWizardForm','TSelectLanguageForm','TSetupForm') and ('broadcaster' in title or klass=='TSelectLanguageForm'):
            return wnd
    return None

def wait_wizard():
    end=time.monotonic()+25
    while time.monotonic()<end:
        w=wizard('setup')
        if w:return w
        time.sleep(.12)
    raise AssertionError('Ventana del asistente no visible')

def controls(wnd):
    result={}
    def add(child,_):
        if not win32gui.IsWindowVisible(child):return
        text=win32gui.GetWindowText(child).replace('&','').strip()
        if text:result[text.casefold()]=child
    win32gui.EnumChildWindows(wnd,add,None)
    return result

def click(wnd,labels,must=True):
    for title,h in controls(wnd).items():
        if any(l in title for l in labels) and win32gui.IsWindowEnabled(h) and win32gui.GetClassName(h) in ('TNewButton','TNewCheckBox','TNewRadioButton','Button','TRadioButton'):
            win32gui.SendMessage(h,win32con.BM_CLICK,0,0);time.sleep(.5);return True
    if must:raise AssertionError((labels,[(t,win32gui.GetClassName(h)) for t,h in controls(wnd).items()]))
    return False

def shot(wnd,name):
    x1,y1,x2,y2=win32gui.GetWindowRect(wnd);w,h=x2-x1,y2-y1
    assert 350<=w<=1600 and 240<=h<=1200,(name,w,h)
    src=win32gui.GetWindowDC(wnd);dc=win32ui.CreateDCFromHandle(src);target=dc.CreateCompatibleDC()
    bmp=win32ui.CreateBitmap();bmp.CreateCompatibleBitmap(dc,w,h);target.SelectObject(bmp)
    try:
        assert ctypes.windll.user32.PrintWindow(wnd,target.GetSafeHdc(),2) or ctypes.windll.user32.PrintWindow(wnd,target.GetSafeHdc(),0)
        data=bmp.GetBitmapBits(True)
        image=QImage(data,w,h,w*4,QImage.Format_RGB32)
        assert image.save(str(out/(name+'.png')))
    finally:
        target.DeleteDC();dc.DeleteDC();win32gui.ReleaseDC(wnd,src);win32gui.DeleteObject(bmp.GetHandle())

with tempfile.TemporaryDirectory(prefix='SRB-Tutorial-',ignore_cleanup_errors=True) as temp:
    file=Path(temp)/'ServiciosRadioBroadcaster_Setup_DEV.exe'
    url='https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v1.70.597-dev/ServiciosRadioBroadcaster_Setup_DEV.exe'
    urllib.request.urlretrieve(url,str(file));assert hashlib.file_digest(file.open('rb'),'sha256').hexdigest()==expected
    print('INSTALADOR-597-SHA256-OK',flush=True)
    process=subprocess.Popen([str(file),'/LANG=spanish','/DIR=C:\\SRB-Videoguia','/NORESTART'])
    try:
        wnd=wait_wizard()
        if win32gui.GetClassName(wnd)=='TSelectLanguageForm':
            click(wnd,('aceptar','ok'));wnd=wait_wizard()
        for step in range(8):
            if click(wnd,('finalizar',),False):break
            info=controls(wnd)
            if any('acepto el acuerdo' in t for t in info):
                shot(wnd,'01-01-licencia');click(wnd,('acepto el acuerdo',));click(wnd,('siguiente',));continue
            if any('escritorio' in t for t in info):
                shot(wnd,'01-02-acceso-directo');click(wnd,('siguiente',));continue
            if any(t=='instalar' for t in info):
                shot(wnd,'01-03-listo-para-instalar');click(wnd,('instalar',));break
            shot(wnd,f'01-paso-opcional-{step:02}');click(wnd,('siguiente',));wnd=wait_wizard()
        end=time.monotonic()+130
        while time.monotonic()<end:
            wnd=wizard('setup')
            if wnd is not None and any('finalizar' in t for t in controls(wnd)):
                shot(wnd,'01-04-finalizar');break
            time.sleep(.25)
        else:raise AssertionError('El instalador no presentó Finalizar')
        process.terminate();process.wait(timeout=12)
    finally:
        if process.poll() is None:process.kill()
