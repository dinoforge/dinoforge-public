"""Install Dino Browser Tool's optional, local-only Whale GPU helper."""
import json
import os
import struct
import subprocess
import sys
from pathlib import Path
import winreg

ROOT=Path(__file__).resolve().parent
HOST="com.dinoforge.wvg_gpu"
ORIGIN="chrome-extension://opmbfpkhjghdldkogjkhehakfhicblck/"
KEY=r"Software\Naver\Naver Whale\NativeMessagingHosts"+"\\"+HOST
MANIFEST=ROOT/"native-host.json"
EXE=ROOT/"gpu-bridge.exe"

def registered():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,KEY) as h:
            return winreg.QueryValueEx(h,"")[0]
    except FileNotFoundError:
        return None

def prepare():
    if sys.version_info<(3,10):raise SystemExit("Python 3.10+ required")
    if not Path(r"C:\Program Files\Naver\Naver Whale\Application\whale.exe").is_file():
        raise SystemExit("64-bit Whale in its default installation path is required.")
    compiler=Path(os.environ.get("WINDIR",r"C:\Windows"))/"Microsoft.NET"/"Framework64"/"v4.0.30319"/"csc.exe"
    if not compiler.is_file():raise SystemExit(".NET Framework C# compiler not found.")
    subprocess.run([str(compiler),"/nologo","/optimize+","/target:exe","/out:"+str(EXE),
                    str(ROOT/"BridgeLauncher.cs")],check=True,timeout=30)
    (ROOT/"python-path.txt").write_text(sys.executable,encoding="utf8")
    (ROOT/"bridge.json").write_text(json.dumps({"origins":[ORIGIN],"allow_apply":True}),encoding="utf8")
    MANIFEST.write_text(json.dumps({"name":HOST,"description":"Dino Browser Tool Whale GPU selection",
                    "path":str(EXE),"type":"stdio","allowed_origins":[ORIGIN]}),encoding="utf8")
    request=json.dumps({"action":"status"}).encode()
    out=subprocess.run([str(EXE),ORIGIN],input=struct.pack("<I",len(request))+request,
                       capture_output=True,check=True,timeout=10).stdout
    if len(out)<4 or struct.unpack("<I",out[:4])[0]!=len(out)-4:
        raise RuntimeError("No valid native response")
    result=json.loads(out[4:])
    if not result.get("ok"):raise RuntimeError("GPU enumeration failed")
    print("GPU helper status:",result)

def main():
    if len(sys.argv)!=2 or sys.argv[1] not in ("verify","install","uninstall"):
        raise SystemExit("Usage: python install-helper.py verify|install|uninstall")
    op=sys.argv[1]
    if (ROOT/"pending.json").exists() or (ROOT/"acceleration.json").exists():
        raise SystemExit("Finish or cancel the GPU change, and close Whale first.")
    prior=registered()
    if op=="uninstall":
        if prior is None:print("Not installed")
        elif prior==str(MANIFEST):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER,KEY)
            print("Removed this helper registration.")
        else:raise SystemExit("Different helper registered; not touched.")
    else:
        if op=="install" and prior not in (None,str(MANIFEST)):
            raise SystemExit("Different helper is already registered; not overwritten.")
        prepare()
        if op=="install":
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER,KEY) as h:
                winreg.SetValueEx(h,"",0,winreg.REG_SZ,str(MANIFEST))
            if registered()!=str(MANIFEST):raise RuntimeError("Registration failed")
            print("Dino Browser Tool GPU helper installed for current user.")
        else:
            print("Verification only; registry untouched.")

if __name__=="__main__":main()
