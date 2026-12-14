"""Verify genuine x86 plugin processing in exact published Broadcaster packages."""
from pathlib import Path
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import urllib.request

INSTALLERS={'485':'be17148c678904a4df754728ed2d149462584c6c1478ce09e83ed7558363ce2d','486':'89ba9430130ffaa84e4d39da768144c41a670fc68cdb4b0186593cb28ea06ddd'}

def pe_machine(path):
 data=path.read_bytes(); p=struct.unpack_from('<I',data,60)[0]; assert data[p:p+4]==b'PE\0\0'; return struct.unpack_from('<H',data,p+4)[0]

@unittest.skipUnless(sys.platform=='win32' and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted' and os.environ.get('GITHUB_REF_NAME')=='ensayo-puente-x86-485-486','isolated Windows diagnostic only')
class VstX86Packages(unittest.TestCase):
 def test_packages(self):
  with tempfile.TemporaryDirectory(prefix='srb-vst-x86-') as td:
   root=Path(td); local=root/'profile';local.mkdir(); env=dict(os.environ,LOCALAPPDATA=str(local),APPDATA=str(local))
   here=Path(__file__).resolve().parents[1]
   vs=Path(os.environ['ProgramFiles(x86)'])/'Microsoft Visual Studio/Installer/vswhere.exe'
   home=subprocess.check_output([str(vs),'-latest','-property','installationPath'],text=True).strip()
   cmd=root/'compile.cmd'; source=here/'packaging/diagnostics/vst-x86-fixture.c'; fx=root/'gain32.dll'
   cmd.write_text(f'@call "{Path(home)/"VC/Auxiliary/Build/vcvars32.bat"}"\n@if errorlevel 1 exit /b 1\ncl.exe /nologo /LD /std:c11 /MT /O2 "{source}" /Fe:"{fx}" /link /EXPORT:VSTPluginMain=_VSTPluginMain\n',encoding='ascii')
   subprocess.run(['cmd.exe','/c',str(cmd)],check=True,cwd=root,timeout=40)
   self.assertEqual(pe_machine(fx),0x14c)
   for v, sha in INSTALLERS.items():
    installer=root/f'setup{v}.exe';app=root/f'app{v}'
    url=f'https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v1.70.{v}-dev/ServiciosRadioBroadcaster_Setup_DEV.exe'
    with urllib.request.urlopen(url,timeout=80) as stream, installer.open('wb') as out:
     while piece:=stream.read(1024*1024):out.write(piece)
    with installer.open('rb') as f:self.assertEqual(hashlib.file_digest(f,'sha256').hexdigest(),sha)
    subprocess.run([str(installer),'/VERYSILENT','/SUPPRESSMSGBOXES','/NOICONS','/NORESTART','/DIR='+str(app)],check=True,timeout=150,env=env)
    host=app/'VSTBridge32.exe'; self.assertEqual(pe_machine(host),0x14c)
    n=512;h=struct.pack('<4sII',b'VST1',n,2);body=struct.pack('<'+str(n*2)+'f',*([.125,-.25]*n))
    proc=subprocess.run([str(host),str(fx),'44100'],input=(h+body)*8,capture_output=True,timeout=15,cwd=app,env=env)
    print('VST32 PACKAGE',v,hashlib.sha256(host.read_bytes()).hexdigest(),'exit',proc.returncode,'stderr',proc.stderr,'bytes',len(proc.stdout),flush=True)
    self.assertEqual(proc.returncode,0)
    self.assertEqual(proc.stdout,(h+struct.pack('<'+str(n*2)+'f',*([.0625,-.125]*n)))*8)
