"""Fail-closed release preflight. Does not create tags or releases.

Evidence review is a human/owner responsibility; this enforces its explicit
record, candidate provenance, restricted release diff, and successful CI.
"""
import argparse
import hashlib
import xml.etree.ElementTree as ET
import json
import re
import subprocess
from pathlib import Path

class Blocked(ValueError):pass
def require(value,message):
    if not value:raise Blocked(message)
def git(root,*args):
    return subprocess.check_output(["git","-C",str(root),*args],text=True).strip()
def document(raw):
    def unique(items):
        result={}
        for key,value in items:
            if key in result:raise Blocked("duplicate manifest key")
            result[key]=value
        return result
    return json.loads(raw,object_pairs_hook=unique)
def verify_evidence(root,candidate,key,row):
    require(isinstance(row,dict) and row.get("result")=="pass","blocked acceptance "+key)
    path=row.get("evidence")
    digest=row.get("sha256")
    require(isinstance(path,str) and re.fullmatch(r"docs/app-integration/evidence/[A-Za-z0-9_-]+[.]md",path),"invalid evidence path "+key)
    require(row.get("candidate")==candidate,"evidence candidate mismatch "+key)
    require(isinstance(digest,str) and re.fullmatch(r"[a-f0-9]{64}",digest),"invalid evidence hash "+key)
    env=row.get("environment")
    require(isinstance(env,dict) and all(isinstance(env.get(k),str) and bool(env[k].strip()) for k in ("os","session","method")),"missing evidence environment "+key)
    # Read the committed blob, not a symlink or a mutable worktree file.
    entry=git(root,"ls-tree",candidate,"--",path)
    require(entry.startswith("100644 blob ") or entry.startswith("100755 blob "),"missing regular candidate evidence "+key)
    raw=subprocess.check_output(["git","-C",str(root),"show",candidate+":"+path])
    require(0<len(raw)<=1048576 and hashlib.sha256(raw).hexdigest()==digest,"evidence hash mismatch "+key)

def verify_defaults(root,candidate):
    schema=ET.fromstring(git(root,"show",candidate+":extension/schemas/org.gnome.shell.extensions.liquid-glass-studio.gschema.xml"))
    keys={k.attrib.get("name"):k.findtext("default") for k in schema.findall(".//key")}
    for name,expected in {
        "island-bridge-enabled":"false",
        "island-bridge-calendar-shared":"false",
        "island-bridge-calendar-sources":"[]",
        "island-bridge-system-tasks":"false",
        "island-bridge-adapters":"[]",
        "island-bridge-prefs":"'{}'",
    }.items():
        require(keys.get(name)==expected,"unsafe candidate default: "+name)

def version_key(version):
    # The display version is also used for release tags and asset names.
    # Compare numeric components, not strings; permit only canonical tags.
    # The stable updater (maintenance.TAG) supports at most five digits per part.
    require(isinstance(version,str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}",version),"invalid version")
    return tuple(map(int,version.split(".")))

def validate(root,version):
    root=Path(root)
    requested=version_key(version)
    name=f"docs/release-evidence/{version}.json"
    manifest=root/name
    require(manifest.is_file() and manifest.stat().st_size<=65536,"missing release review manifest")
    data=document(manifest.read_text())
    require(isinstance(data,dict),"invalid review")
    require(data.get("version")==version and data.get("approved") is True,"no explicit release approval")
    candidate=data.get("candidate")
    require(isinstance(candidate,str) and re.fullmatch(r"[0-9a-f]{40}",candidate),"invalid candidate SHA")
    run=data.get("ciRun")
    require(type(run) is int and run>0,"invalid candidate run")
    require(candidate!=git(root,"rev-parse","HEAD"),"must review a prior candidate")
    require(subprocess.run(["git","-C",str(root),"merge-base","--is-ancestor",candidate,"HEAD"],capture_output=True).returncode==0,"candidate not ancestor")
    old=document(git(root,"show",candidate+":extension/metadata.json"))
    new=document((root/"extension/metadata.json").read_text())
    require(new.get("version-name")==version and requested>version_key(old.get("version-name")),"version not advanced")
    require(type(new.get("version")) is int and type(old.get("version")) is int and new["version"]>old["version"],"metadata number not advanced")
    require({k:v for k,v in old.items() if k not in ("version","version-name")}=={k:v for k,v in new.items() if k not in ("version","version-name")},"metadata runtime changed")
    allowed={"extension/metadata.json",f"docs/RELEASE-{version}.md",name}
    changed=set(git(root,"diff","--name-only",candidate,"HEAD").splitlines())
    require(changed<=allowed and allowed<=changed,"release diff not limited to version, notes and review")
    require(not git(root,"status","--porcelain","--untracked-files=no"),"tracked worktree modified")
    tests=data.get("acceptance")
    require(isinstance(tests,dict) and set(tests)=={f"A{i:02d}" for i in range(1,14)},"incomplete acceptance")
    for key,row in tests.items():
        verify_evidence(root,candidate,key,row)
    verify_defaults(root,candidate)
    exclusions=data.get("excludedPackages")
    require(isinstance(exclusions,list) and all(isinstance(x,str) and re.fullmatch(r"LB-(0[1-9]|1[0-9]|2[0-2])",x) for x in exclusions) and len(exclusions)==len(set(exclusions)) and set(exclusions)=={"LB-11","LB-12"},"missing owner exclusions")
    require(data.get("desktopVerified") is True and data.get("powerVerified") is True and data.get("rollbackVerified") is True,"missing desktop/power/rollback confirmation")
    return candidate,run
def verify_run(candidate,run,response):
    require(response.get("id")==run and response.get("head_sha")==candidate and response.get("head_branch")=="main"
            and response.get("status")=="completed" and response.get("conclusion")=="success"
            and response.get("event")=="push" and response.get("path")==".github/workflows/ci.yml","candidate CI not verified")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("version");p.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument("--repository",required=True)
    a=p.parse_args()
    try:
        candidate,run=validate(a.root,a.version)
        require(re.fullmatch(r"[\w.-]+/[\w.-]+",a.repository),"invalid repository")
        result=document(subprocess.check_output(["gh","api",f"repos/{a.repository}/actions/runs/{run}"],text=True))
        verify_run(candidate,run,result)
        print("Release guard: verified candidate "+candidate)
    except (Blocked,OSError,ValueError,ET.ParseError,subprocess.CalledProcessError) as e:
        p.exit(1,"Release blocked: "+str(e)+"\n")
if __name__=="__main__":main()
