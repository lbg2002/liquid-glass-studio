"""Local checkout installer: preflight, ownership, exclusive creation, rollback.

Legacy entries are adopted only if they exactly match this checkout.
The advisory lock serializes our installer, not hostile same-UID programs.
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

UUID="liquid-glass-studio@lbg2002.github.io"
APP="io.github.lbg2002.LiquidGlassStudio"
MAX=1024*1024
class Conflict(ValueError):pass

def directory(path,home,create=False):
    if not path.is_relative_to(home):raise Conflict("Destination outside HOME")
    current=home
    for name in path.relative_to(home).parts:
        current=current/name
        try:info=current.lstat()
        except FileNotFoundError:
            if not create:return False
            current.mkdir(mode=0o755)
            info=current.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o022:
            raise Conflict("Unsafe destination directory: "+str(current))
    return True

def read(path,home):
    if not directory(path.parent,home):return None
    try:info=path.lstat()
    except FileNotFoundError:return None
    if info.st_uid!=os.getuid():raise Conflict("Foreign owner: "+str(path))
    if stat.S_ISLNK(info.st_mode):return ("link",os.readlink(path),0)
    if not stat.S_ISREG(info.st_mode) or info.st_size>MAX or info.st_nlink!=1:
        raise Conflict("Not a managed regular file: "+str(path))
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        actual=os.fstat(stream.fileno())
        if (actual.st_dev,actual.st_ino)!=(info.st_dev,info.st_ino):raise Conflict("Destination changed")
        raw=stream.read(MAX+1)
    if len(raw)>MAX:raise Conflict("Oversize destination")
    return ("file",raw,stat.S_IMODE(info.st_mode))

def signature(value):
    if value is None:return None
    kind,data,mode=value
    return {"kind":kind,"value":data if kind=="link" else hashlib.sha256(data).hexdigest(),"mode":mode}

def equal(a,b):
    return a is not None and b is not None and a[:2]==b[:2]

def desktop(home):
    exe=str(home/".local/bin/liquid-shell")
    # The historical spelling is retained for normal paths. Fail closed on
    # unusual shell/desktop field-code characters rather than misquote Exec.
    if any(not (c.isalnum() or c in "/._- ") for c in exe):raise Conflict("Unsupported HOME path")
    arg='"'+exe+'"' if " " in exe else exe
    return (f"[Desktop Entry]\nType=Application\nName=Liquid Shell\nName[zh_CN]=Liquid Shell 液态桌面\n"
        f"Comment=iOS 27 低功耗触碰即渲液态玻璃与实时灵动岛管理器\nExec={arg}\nIcon={APP}\n"
        "Terminal=false\nCategories=Settings;DesktopSettings;GTK;\nStartupNotify=true\n").encode()

def desired(root,home):
    links={f".local/share/gnome-shell/extensions/{UUID}":"extension"}
    links.update({".local/bin/"+name:"bin/"+name for name in ("liquid-shell","liquid-glass-studio","liquid-ctl","liquid-agent")})
    links[".local/bin/liquid-drop-hub"]="app/drop_hub.py"
    entries={home/k:("link",str(root/v),0) for k,v in links.items()}
    entries[home/f".local/share/icons/hicolor/scalable/apps/{APP}.svg"]=("file",(root/f"assets/{APP}.svg").read_bytes(),0o644)
    entries[home/f".local/share/applications/{APP}.desktop"]=("file",desktop(home),0o644)
    return entries

def replace(path,old,new,home):
    if read(path,home)!=old:raise Conflict("Destination changed: "+str(path))
    if new is None:
        if old is not None:path.unlink()
        return
    directory(path.parent,home,True)
    kind,data,mode=new
    if kind=="link" and old is None:
        os.symlink(data,path);return
    fd,tmp=tempfile.mkstemp(prefix=".liquid-install-",dir=path.parent)
    temp=Path(tmp)
    try:
        if kind=="link":
            os.close(fd);temp.unlink();os.symlink(data,temp)
        else:
            with os.fdopen(fd,"wb") as stream:
                os.fchmod(stream.fileno(),mode);stream.write(data);stream.flush();os.fsync(stream.fileno())
        if read(path,home)!=old:raise Conflict("Destination changed: "+str(path))
        if old is None:os.link(temp,path,follow_symlinks=False)
        else:os.replace(temp,path)
    finally:temp.unlink(missing_ok=True)

@contextlib.contextmanager
def lock(home):
    parent=home/".local/share/liquid-shell"
    directory(parent,home,True)
    fd=os.open(parent/"install.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)!=0o600:
            raise Conflict("Unsafe installer lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield parent/"install-owned-v1.json"
    finally:os.close(fd)

def transaction(root,home,action,*,prepare=lambda:None,write=replace):
    root=Path(root).resolve(strict=True);home=Path(home).resolve(strict=True)
    if home.stat().st_uid!=os.getuid():raise Conflict("HOME must be user-owned")
    if action not in ("install","uninstall"):raise Conflict("Invalid action")
    entries=desired(root,home)
    with lock(home) as ledger:
        old_ledger=read(ledger,home);owned={}
        if old_ledger is not None:
            if old_ledger[0]!="file" or old_ledger[2]!=0o600:raise Conflict("Invalid ownership ledger")
            data=json.loads(old_ledger[1])
            if not isinstance(data,dict) or data.get("v")!=1 or data.get("root")!=str(root) or not isinstance(data.get("entries"),dict):
                raise Conflict("Installer ledger belongs to another checkout")
            owned=data["entries"]
            if set(owned)!={str(p.relative_to(home)) for p in entries}:raise Conflict("Invalid ownership entries")
        before={p:read(p,home) for p in entries}
        for p,want in entries.items():
            old=before[p]
            if old is None:continue
            if old_ledger is not None:
                if signature(old)!=owned.get(str(p.relative_to(home))):raise Conflict("Modified or foreign destination: "+str(p))
            elif not equal(old,want):raise Conflict("Unowned destination; preserve and review: "+str(p))
        prepare()
        after={p:(None if action=="uninstall" else before[p] if equal(before[p],want) else want) for p,want in entries.items()}
        if action=="install":
            body=json.dumps({"v":1,"root":str(root),"entries":{str(p.relative_to(home)):signature(v) for p,v in after.items()}},sort_keys=True).encode()
            next_ledger=("file",body,0o600)
        else:next_ledger=None
        changes=[(p,before[p],v) for p,v in after.items() if before[p]!=v]
        if old_ledger!=next_ledger:changes.append((ledger,old_ledger,next_ledger))
        completed=[]
        try:
            for p,old,new in changes:
                write(p,old,new,home);completed.append((p,old,new))
        except BaseException:
            errors=[]
            for p,old,new in reversed(completed):
                try:replace(p,new,old,home)
                except (OSError,Conflict):errors.append(str(p))
            if errors:raise Conflict("Rollback incomplete; preserve and inspect: "+", ".join(errors))
            raise
        return len(changes)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=("install","uninstall"))
    args=parser.parse_args();root=Path(__file__).resolve().parents[1];home=Path.home()
    def prepare():
        if args.action=="install":
            # Never repair permissions in the source checkout. A mode change
            # dirties Git and makes Maintenance.clean() refuse the next update.
            resolved_home=home.resolve()
            for dest,entry in desired(root,resolved_home).items():
                if dest.parent==resolved_home/".local/bin":
                    source=Path(entry[1])
                    if not stat.S_ISREG(source.lstat().st_mode) or not os.access(source,os.X_OK):
                        raise Conflict("Expected executable source; check checkout or archive: "+str(source))
            # A current source checkout must deploy its matching receiver before links change.
            # An archive already contains the verified executable; never compile on first receive.
            if (root/"transfer/Cargo.toml").is_file():
                binary=root/"libexec/liquid-transfer"
                if (root/".git").exists():
                    subprocess.run(["/bin/bash",str(root/"scripts/build-transfer.sh")],cwd=root,check=True)
                if not binary.is_file() or not os.access(binary,os.X_OK):
                    raise Conflict("Missing executable transfer service; use the complete package or build first")
            subprocess.run(["glib-compile-schemas","--strict",str(root/"extension/schemas")],check=True)
        elif shutil.which("gnome-extensions"):
            listed=subprocess.run(["gnome-extensions","list","--enabled"],check=True,text=True,capture_output=True)
            if UUID in listed.stdout.splitlines():subprocess.run(["gnome-extensions","disable",UUID],check=True)
    try:count=transaction(root,home,args.action,prepare=prepare)
    except (Conflict,OSError,ValueError,subprocess.CalledProcessError) as exc:
        parser.exit(1,"Liquid Shell: "+str(exc)+"\n")
    for cmd,path in (("update-desktop-database",home/".local/share/applications"),("gtk-update-icon-cache",home/".local/share/icons/hicolor")):
        if shutil.which(cmd) and path.is_dir():
            subprocess.run([cmd,*(["-f","-t"] if cmd=="gtk-update-icon-cache" else []),str(path)],check=False,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    print(f"Liquid Shell: {args.action} completed ({count} changes). User settings and grants preserved.")
if __name__=="__main__":main()
