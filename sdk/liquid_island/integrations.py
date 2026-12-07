"""Explicit, local-only integration. No subprocess config editors, no network.
Only owned entries are removed; foreign changes are never overwritten on uninstall.
"""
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
import tomllib
from .policy import GrantStore, PolicyError

ROOT=Path(__file__).resolve().parents[2]
HOSTS={'codex':('Codex','codex'), 'zcode':('ZCode','zcode'), 'dsh':('DeepSeek Harness','dsh')}
SERVER='liquid_island'
BEGIN='# BEGIN Liquid Island managed MCP'
END='# END Liquid Island managed MCP'
LIMIT=2*1024*1024
def digest(value):return hashlib.sha256(value).hexdigest()
def read(path):
    try:
        st=path.lstat()
    except FileNotFoundError:return None
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_size>LIMIT:
        raise PolicyError('Refusing nonregular, foreign or oversized file: '+str(path))
    with path.open('rb') as stream:
        data=stream.read(LIMIT+1)
    if len(data)>LIMIT:raise PolicyError('File too large')
    return data
def atomic(path,data,expected):
    if read(path)!=expected:raise PolicyError('Concurrent edit: '+str(path))
    if data==expected:return
    if data is None:
        path.unlink();return
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.liquid-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        if read(path)!=expected:raise PolicyError('Concurrent edit: '+str(path))
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def dump(value):return (json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode()
def obj(raw):
    def pairs(items):
        result={}
        for k,v in items:
            if k in result:raise PolicyError('Duplicate JSON key')
            result[k]=v
        return result
    value=json.loads(raw or b'{}',object_pairs_hook=pairs)
    if not isinstance(value,dict):raise PolicyError('Expected JSON object')
    return value
def check_tree(path,home):
    # Never traverse a symlink outside the selected user home.
    if not path.is_relative_to(home):raise PolicyError('Path outside user home')
    for p in (path,*path.parents):
        if p==home:break
        if p.is_symlink():raise PolicyError('Symlink path requires manual setup: '+str(p))
def toml_block(entry):
    return ('\n'+BEGIN+'\n[mcp_servers.'+SERVER+']\ncommand = '+json.dumps(entry['command'],ensure_ascii=False)+
            '\nargs = '+json.dumps(entry['args'],ensure_ascii=False)+'\n'+END+'\n').encode()
def config_change(host,raw,entry,old=None,remove=False):
    if host=='codex':
        text=(raw or b'').decode()
        parsed=tomllib.loads(text)
        servers=parsed.get('mcp_servers',{})
        if not isinstance(servers,dict):raise PolicyError('Invalid MCP table')
        existing=servers.get(SERVER)
        if old is not None:
            block=toml_block(old).decode()
            if existing!=old or text.count(block)!=1:raise PolicyError('Managed Codex entry changed; edit manually')
            text=text.replace(block,'',1)
        elif existing is not None or BEGIN in text or END in text:raise PolicyError('Existing Codex MCP entry; no overwrite')
        if not remove:text+=toml_block(entry).decode()
        tomllib.loads(text)
        return text.encode()
    data=obj(raw)
    mcp=data.get('mcp',{})
    if not isinstance(mcp,dict):raise PolicyError('Invalid ZCode MCP configuration')
    servers=mcp.get('servers',{})
    if not isinstance(servers,dict):raise PolicyError('Invalid ZCode servers')
    existing=servers.get(SERVER)
    if old is not None and existing!=old:raise PolicyError('Managed ZCode entry changed; edit manually')
    if old is None and SERVER in servers:raise PolicyError('Existing ZCode MCP entry; no overwrite')
    if remove:servers.pop(SERVER,None)
    else:servers[SERVER]=entry
    mcp['servers']=servers;data['mcp']=mcp
    return dump(data)

class Integrations:
    def __init__(self,home=None,store=None,root=ROOT):
        self.home=Path(home or Path.home()).resolve()
        self.store=store or GrantStore()
        self.root=Path(root).resolve()
    def paths(self,host):
        if host not in HOSTS:raise PolicyError('Unsupported host')
        # Default documented user paths. Do not modify an inactive default profile.
        variable={'codex':'CODEX_HOME','dsh':'DSH_HOME'}.get(host)
        if variable and os.environ.get(variable) and Path(os.environ[variable]).expanduser().resolve()!=self.home/('.'+host):
            raise PolicyError('Custom '+variable+' requires manual setup')
        skills={'codex':'.agents/skills','zcode':'.zcode/skills','dsh':'.dsh/skills'}
        skill=self.home/skills[host]/'liquid-island'/'SKILL.md'
        config=self.home/({'codex':'.codex/config.toml','zcode':'.zcode/cli/config.json','dsh':'.dsh/skills/liquid-island/mcp-entry.yml'}[host])
        manifest=self.store.root/('.integration-'+host+'.json')
        for path in (skill,config):check_tree(path,self.home)
        return skill,config,manifest
    def runtime_paths(self):
        root=self.home/'.local/share/liquid-shell'
        check_tree(root,self.home)
        managed=root/'mcp-runtime-v1'
        check_tree(managed,self.home)
        return managed,root/'mcp-venv'
    def runtime_status(self):
        managed,legacy=self.runtime_paths()
        ready=(managed/'.liquid-ready').is_file() and (managed/'bin/python').is_file()
        return {'managedReady':ready,'legacyPresent':(legacy/'bin/python').is_file(),
                'path':str(managed),'installAllowed':not managed.exists()}
    def install_runtime(self):
        """Explicit owner-side action. Never change an existing venv or start a service."""
        managed,_=self.runtime_paths();parent=managed.parent
        parent.mkdir(parents=True,exist_ok=True)
        fd=os.open(parent/'.mcp-runtime.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:raise PolicyError('Unsafe runtime lock')
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:raise PolicyError('Runtime installation already running') from exc
            if self.runtime_status()['managedReady']:return {'ok':True,'changed':False,**self.runtime_status()}
            if managed.exists():raise PolicyError('Incomplete runtime exists; inspect it manually before retrying')
            managed.mkdir(mode=0o700)
            try:
                python=str(managed/'bin/python')
                def run(args,timeout):
                    subprocess.run(args,check=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=timeout)
                run(['/usr/bin/python3','-m','venv','--system-site-packages',str(managed)],60)
                run([python,'-m','pip','--disable-pip-version-check','--no-input','install','--only-binary=:all:','--timeout','15','--retries','1','-r',str(self.root/'sdk/requirements-mcp.txt')],180)
                run([python,'-c','from gi.repository import Gio, GLib; from mcp.server.fastmcp import FastMCP'],15)
                (managed/'.liquid-ready').write_text('v1\n',encoding='utf-8')
            except (OSError,subprocess.SubprocessError) as exc:
                # Only the directory created by this invocation is removed.
                shutil.rmtree(managed)
                raise PolicyError('Runtime setup failed; check python3-venv, PyGObject and pip network access') from exc
            return {'ok':True,'changed':True,**self.runtime_status()}
        finally:os.close(fd)
    def entry(self,host,mode='standard'):
        managed,legacy=self.runtime_paths()
        python=(managed if self.runtime_status()['managedReady'] else legacy)/'bin/python'
        if mode not in ('standard','lite'):raise PolicyError('Invalid MCP mode')
        if mode=='lite':python=Path('/usr/bin/python3')
        entry={'command':str(python),'args':[str(self.root/'bin/liquid-agent'),'serve-lite' if mode=='lite' else 'serve','--profile',host]}
        if host=='zcode':entry['type']='stdio'
        return entry
    def skill(self):
        return (self.root/'skills/liquid-island/SKILL.md').read_bytes()
    def _manifest(self,path):
        raw=read(path)
        return obj(raw) if raw else None
    def plan(self,host,mode=None):
        skill,config,manifest=self.paths(host)
        existing=self._manifest(manifest)
        current_mode='lite' if existing and existing.get('entry',{}).get('args',[None,None])[1:2]==['serve-lite'] else 'standard'
        mode=mode or current_mode
        entry=self.entry(host,mode)
        result={'host':host,'name':HOSTS[host][0],'detected':bool(shutil.which(HOSTS[host][1]) or (self.home/('.'+host)).is_dir()),
                'skill':str(skill),'config':str(config),'mcpMode':'manual-profile-snippet' if host=='dsh' else 'automatic',
                'runtimeReady':Path(entry['command']).is_file(),
                'mode':mode,'currentMode':current_mode if existing else None,
                'runtimeManaged':self.runtime_status()['managedReady'],
                'managed':self._manifest(manifest) is not None,
                'profile':host,'defaultScopes':['display','interact','weather.read'],'requiresRestart':True}
        return result
    def list(self):
        rows=[]
        for host in HOSTS:
            try:rows.append(self.plan(host))
            except (OSError,ValueError,PolicyError) as exc:rows.append({'host':host,'name':HOSTS[host][0],'blocked':str(exc)})
        return rows
    def probe(self,host):
        plan=self.plan(host)
        if not plan['managed']:raise PolicyError('Install integration first')
        if not plan['runtimeReady']:raise PolicyError('MCP runtime missing; follow LOCAL-INTEGRATION.md')
        self.store.authorize(host)
        # Test the command that is actually registered, not a newer unused runtime.
        skill,config,manifest=self.paths(host)
        owned=self._manifest(manifest)
        entry=owned['entry']
        raw=read(config)
        if read(skill) is None or digest(read(skill))!=owned['skillHash']:raise PolicyError('Managed Skill changed or missing')
        if host=='dsh':
            if raw!=self._snippet(entry):raise PolicyError('Managed snippet changed or missing')
        else:
            # Validate exact ownership without writing any file.
            config_change(host,raw,entry,old=entry,remove=True)
        if entry!=self.entry(host,plan['mode']):raise PolicyError('Integration needs upgrade before testing')
        if plan['mode']=='lite':
            from .lite_probe import probe
            return probe(entry,host)
        # Local self-test only, no host launch or network. Never print third-party stderr.
        env=dict(os.environ)
        env.pop('LIQUID_ACTIVITY_TOKEN',None)
        try:
            proc=subprocess.run([entry['command'],str(self.root/'sdk'/'probe_mcp.py'),host],env=env,
                capture_output=True,text=True,timeout=20)
            if proc.returncode:raise PolicyError('Local MCP handshake failed; check runtime, grant and liquid-ctl doctor')
            result=json.loads(proc.stdout)
        except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
            raise PolicyError('Local MCP probe failed') from exc
        if result.get('ok') is not True:raise PolicyError('Local MCP probe rejected')
        return result
    def _snippet(self,entry):
        return ('# Add this entry to the intended DSH profile using its MCP manager.\n'
                '- id: mcp-liquid-island\n  name: "@deepseek-ai/dsh-mcp-client"\n  config:\n'
                '    serverName: liquid_island\n    transport: stdio\n    command: '+json.dumps(entry['command'])+
                '\n    args: '+json.dumps(entry['args'])+'\n    toolLoading: on-demand\n').encode()
    def apply(self,host,remove=False,mode=None):
        skill,config,manifest=self.paths(host)
        with self.store._lock():
            old=self._manifest(manifest)
            sr,cr,mr=read(skill),read(config),read(manifest)
            current_mode='lite' if old and old.get('entry',{}).get('args',[None,None])[1:2]==['serve-lite'] else 'standard'
            mode=mode or current_mode
            entry=self.entry(host,mode)
            if remove and old is None:return {'ok':True,'changed':False}
            if old is not None:
                if old.get('host')!=host or old.get('skillHash')!=digest(sr or b'') or not isinstance(old.get('entry'),dict):
                    raise PolicyError('Managed Skill or manifest changed; no overwrite')
            elif sr is not None or skill.parent.exists():
                raise PolicyError('Existing skill directory; no overwrite')
            if host=='zcode' and not remove:
                features=obj(cr).get('features',{})
                if not isinstance(features,dict) or features.get('mcp') is False:
                    raise PolicyError('ZCode MCP feature disabled; enable it in the host settings first')
                # Native config takes precedence over all .agents MCP servers.
                # Refuse to silently disable them.
                shared=self.home/'.agents/mcp.json';check_tree(shared,self.home)
                mcp=obj(cr).get('mcp',{})
                if not isinstance(mcp,dict) or not isinstance(mcp.get('servers',{}),dict):raise PolicyError('Invalid ZCode MCP configuration')
                native=mcp.get('servers',{})
                if not native and obj(read(shared)).get('mcpServers'):
                    raise PolicyError('ZCode shared MCP servers would be shadowed; migrate them manually first')
            if host=='dsh':
                if old and cr!=self._snippet(old['entry']):raise PolicyError('Managed snippet changed')
                if not old and cr is not None:raise PolicyError('Existing DSH snippet')
                new_config=None if remove else self._snippet(entry)
            else:
                new_config=config_change(host,cr,entry,old['entry'] if old else None,remove)
                if remove and old.get('originalMissing') and new_config in (b'',b'{\n  "mcp": {\n    "servers": {}\n  }\n}\n'):
                    new_config=None
            new_skill=None if remove else self.skill()
            new_manifest=None if remove else dump({'host':host,'entry':entry,'skillHash':digest(new_skill),
                'originalMissing':old.get('originalMissing',False) if old else cr is None})
            # Backup before edits, private mode. Keep one latest backup per host.
            # The backups may contain existing credentials: never expose them in API or logs.
            if cr is not None and cr!=new_config:
                backup=self.store.root/('.integration-'+host+'.backup')
                atomic(backup,cr,read(backup))
            changes=[(skill,sr,new_skill),(config,cr,new_config),(manifest,mr,new_manifest)]
            completed=[]
            try:
                for path,before,after in changes:
                    atomic(path,after,before)
                    completed.append((path,before,after))
            except BaseException:
                for path,before,after in reversed(completed):
                    atomic(path,before,after)
                raise
            if remove:
                try:skill.parent.rmdir()
                except OSError:pass
            return {'ok':True,'changed':any(a!=b for _,a,b in changes),'host':host,
                    'mcpMode':'manual-profile-snippet' if host=='dsh' else 'automatic',
                    'profile':host,'requiresRestart':True}
