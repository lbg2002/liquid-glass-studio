"""Owner-only stable release discovery and transactional Git checkout update.
No polling, no sudo, no automatic execution of downloaded scripts.
"""
import contextlib
import fcntl
import json
import os
import select
import sys
from pathlib import Path
import re
import subprocess
import urllib.request
import urllib.error
from urllib.parse import urlparse
from .policy import GrantStore,PolicyError,component_lock
from .integrations import read,atomic,dump,obj
from .monitor import AgentMonitor

ROOT=Path(__file__).resolve().parents[2]
REPO='https://github.com/lbg2002/liquid-glass-studio.git'
API='https://api.github.com/repos/lbg2002/liquid-glass-studio/releases/latest'
UUID='liquid-glass-studio@lbg2002.github.io'
TAG=re.compile(r'v?([0-9]{1,5})\.([0-9]{1,5})\.([0-9]{1,5})\Z')
SHA=re.compile(r'[a-f0-9]{40}\Z')

def version(value):
    if not isinstance(value,str):raise PolicyError('Invalid version')
    m=re.fullmatch(r'v?([0-9]{1,5})\.([0-9]{1,5})\.([0-9]{1,5})(?:-rc\.([0-9]{1,5}))?',value)
    if not m:raise PolicyError('Unsupported version format')
    return tuple(map(int,m.groups()[:3]))+(1 if m[4] is None else 0,int(m[4] or 0))

def latest_release():
    req=urllib.request.Request(API,headers={'Accept':'application/vnd.github+json','User-Agent':'LiquidGlassStudio-update'})
    try:
        with urllib.request.urlopen(req,timeout=8) as response:
            if urlparse(response.geturl()).hostname!='api.github.com':raise PolicyError('Unexpected update origin')
            raw=response.read(524289)
        if len(raw)>524288:raise PolicyError('Release response exceeds limit')
        data=json.loads(raw)
    except urllib.error.HTTPError as exc:
        if exc.code==404:return None
        raise PolicyError('GitHub release query failed') from exc
    except (OSError,ValueError) as exc:raise PolicyError('GitHub release query failed') from exc
    if not isinstance(data,dict) or data.get('draft') is not False or data.get('prerelease') is not False or not isinstance(data.get('tag_name'),str) or not TAG.fullmatch(data['tag_name']):
        raise PolicyError('No supported stable release tag')
    return data

def latest():
    release = latest_release()
    return release['tag_name'] if release else None

class Maintenance:
    def __init__(self,root=ROOT,store=None,release=latest):
        self.root=Path(root).resolve();self.store=store or GrantStore();self.release=release
        self.state=self.store.root/'.maintenance.json'
        self.result_path=self.store.root/'.maintenance-result.json'
    @contextlib.contextmanager
    def lock(self):
        # Do not hold the grant/journal lock while downloading a release.
        self.store._directory()
        fd=self.store._open_private(self.store.root/'.maintenance.lock',os.O_RDWR|os.O_CREAT|os.O_NONBLOCK)
        try:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:raise PolicyError('Another maintenance operation is running') from exc
            yield
        finally:os.close(fd)
    def _run(self,args,timeout=20):
        env=dict(os.environ,GIT_TERMINAL_PROMPT='0',GIT_OPTIONAL_LOCKS='0')
        # Inherited Git control variables must not redirect the checkout.
        for key in list(env):
            if key.startswith('GIT_') and key not in ('GIT_TERMINAL_PROMPT','GIT_OPTIONAL_LOCKS'):env.pop(key)
        try:
            r=subprocess.run(args,cwd=self.root,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=timeout)
            if r.returncode:raise PolicyError('Maintenance command failed: '+args[0])
            return r.stdout.strip()
        except (OSError,subprocess.TimeoutExpired) as exc:raise PolicyError('Maintenance command unavailable or timed out') from exc
    def git(self,*args,timeout=20):
        return self._run(['git','-c','core.hooksPath=/dev/null','-c','submodule.recurse=false','-c','protocol.file.allow=never',*args],timeout)
    def checkout(self):
        if not (self.root/'.git').is_dir() or self.git('rev-parse','--show-toplevel')!=str(self.root):
            raise PolicyError('Only a normal Git checkout supports this update mode')
        remote=self.git('remote','get-url','origin')
        if remote not in (REPO,REPO[:-4],'git@github.com:lbg2002/liquid-glass-studio.git'):
            raise PolicyError('Unexpected origin; update manually')
        sha=self.git('rev-parse','HEAD')
        if not SHA.fullmatch(sha):raise PolicyError('Invalid checkout')
        return sha
    def clean(self):
        sha=self.checkout()
        if self.git('status','--porcelain','--untracked-files=normal'):raise PolicyError('Local changes exist; commit or move them before updating')
        for name in ('MERGE_HEAD','CHERRY_PICK_HEAD','REVERT_HEAD','rebase-merge','rebase-apply','BISECT_LOG'):
            if (self.root/'.git'/name).exists():raise PolicyError('Git operation in progress')
        return sha
    def current_version(self,sha=None):
        raw=self.git('show',sha+':extension/metadata.json') if sha else (self.root/'extension/metadata.json').read_text()
        data=json.loads(raw)
        if data.get('uuid')!=UUID:raise PolicyError('Wrong extension identity')
        value=data.get('version-name')
        version(value);return value
    def _state(self):
        self.store._directory()
        raw=read(self.state)
        if raw is None:return None
        data=obj(raw)
        if data.get('root')!=str(self.root) or data.get('phase') not in ('staged','applying','applied','rolling-back') or not all(isinstance(data.get(k),str) and SHA.fullmatch(data[k]) for k in ('previous','target')) or not isinstance(data.get('tag'),str) or not TAG.fullmatch(data['tag']):
            raise PolicyError('Invalid update state; inspect manually')
        return data
    def _save(self,state):
        atomic(self.state,dump(state) if state is not None else None,read(self.state))
    def status(self):
        state=self._state()
        return {'version':self.current_version(),'state':state}
    def check(self):
        installed=self.current_version()
        tag=self.release()
        return {'version':installed,'latest':tag,'available':bool(tag and version(tag)>version(installed))}
    def fetch(self,tag):
        # Fetch only the validated exact official stable tag, not a mutable branch.
        self.git('fetch','--no-tags','--no-recurse-submodules',REPO,'refs/tags/'+tag,timeout=90)
        return self.git('rev-parse','FETCH_HEAD^{commit}')
    def stage(self,expected_tag=None):
        with self.lock():
            old=self._state()
            if old and old['phase'] in ('applying','rolling-back'):raise PolicyError('Interrupted update; recover first')
            previous=self.clean();tag=self.release()
            if expected_tag is not None and tag!=expected_tag:raise PolicyError('Latest release changed; check again')
            if not tag or not TAG.fullmatch(tag) or version(tag)<=version(self.current_version(previous)):raise PolicyError('No newer stable release')
            target=self.fetch(tag)
            if not SHA.fullmatch(target) or version(self.current_version(target))!=version(tag):raise PolicyError('Release metadata does not match stable tag')
            if self.clean()!=previous:raise PolicyError('Checkout changed during staging')
            state={'root':str(self.root),'phase':'staged','previous':previous,'target':target,'tag':tag}
            # Pin both commits so Git GC cannot discard rollback/staged versions.
            self.git('update-ref','refs/liquid-shell/previous',previous)
            self.git('update-ref','refs/liquid-shell/target',target)
            self._save(state);return state
    def active_components(self,proc=Path('/proc')):
        """One-shot, same-UID Linux process inspection; no signals or polling."""
        entrypoints={self.root/p for p in ('app/main.py','app/drop_hub.py','app/transfer_worker.py','app/transfer_picker.py',
            'libexec/liquid-transfer','transfer/target/release/liquid-transfer',
            'bin/liquid-glass-studio','bin/liquid-shell','bin/liquid-agent','bin/liquid-ctl',
            'sdk/liquid_island/mcp_server.py','sdk/liquid_island/mcp_lite.py')}
        names={p.name for p in entrypoints}|{'host'}
        config=Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config').resolve()
        hosts=config/'liquid-shell/browser-components/v1'
        active=set()
        try:
            for process in proc.iterdir():
                if not process.name.isdecimal() or int(process.name)==os.getpid():continue
                try:
                    if process.stat().st_uid!=os.getuid():continue
                    with (process/'cmdline').open('rb') as stream:raw=stream.read(131073)
                    if len(raw)>131072:raise PolicyError('Cannot verify local component processes')
                    args=[os.fsdecode(v) for v in raw.split(bytes([0])) if v]
                    if not args:continue
                    # Only inspect plausible script/launcher arguments; never expose argv.
                    for arg in args[:4]:
                        if not arg or arg.startswith('-'):continue
                        path=Path(arg)
                        if path.name not in names:continue
                        if not path.is_absolute():
                            path=(process/'cwd').readlink()/path
                        path=path.resolve()
                        if path in entrypoints:
                            active.add('local application or CLI');break
                        if path.name=='host' and path.parent.parent==hosts:
                            active.add('browser native host');break
                except (FileNotFoundError,ProcessLookupError):continue
                except PermissionError as exc:
                    raise PolicyError('Cannot verify local component processes') from exc
        except OSError as exc:
            raise PolicyError('Cannot inspect local component processes') from exc
        return active

    def require_quiet(self):
        # Do not edit live extension source. Owner must close settings, drop hub,
        # and local agent hosts before invoking the apply/rollback CLI.
        if UUID in self._run(['gnome-extensions','list','--enabled']).splitlines():raise PolicyError('Disable Liquid Glass Studio extension first')
        if AgentMonitor(self.store).sessions():raise PolicyError('Close running local MCP hosts first')
        if self.active_components():raise PolicyError('Close Liquid Glass settings, Drop Hub, local CLI and browser hosts first')
    def transfer_ready(self,sha):
        # Build identifiers are required even when only the UI changed: the
        # runtime deliberately rejects stale/missing transfer components.
        binary=self.root/'libexec/liquid-transfer'
        try:
            return (binary.is_file() and not binary.is_symlink() and
                    os.access(binary,os.X_OK) and
                    binary.with_suffix('.rev').read_text().strip()==sha)
        except (OSError,UnicodeError):
            return False
    def compile(self):
        self._run(['glib-compile-schemas','--strict',str(self.root/'extension/schemas')])
    def ensure_transfer(self,*,allow_build=True):
        if (self.root/'transfer/Cargo.toml').is_file():
            sha=self.checkout()
            if not self.transfer_ready(sha) and allow_build:
                try:
                    self._run(['/bin/bash',str(self.root/'scripts/build-transfer.sh')],timeout=900)
                except PolicyError as exc:
                    raise PolicyError('传输服务构建失败，请检查 Rust、网络及依赖；不会确认本次更新') from exc
            if self.checkout()!=sha or not self.transfer_ready(sha):
                raise PolicyError('传输服务缺失或与当前版本不匹配；不会确认本次更新')
    def switch(self,sha):
        self.git('switch','--detach','--no-overwrite-ignore',sha,timeout=60)
        self.compile()
    def apply(self,expected_target=None,*,after_switch=None):
        with self.lock(), component_lock(self.store,exclusive=True):
            self.require_quiet()
            state=self._state()
            if not state or state['phase']!='staged' or self.clean()!=state['previous']:raise PolicyError('No applicable staged update')
            if expected_target is not None and state['target']!=expected_target:raise PolicyError('Staged target changed; check again')
            if version(self.current_version(state['target']))!=version(state['tag']):raise PolicyError('Staged version changed')
            self.require_quiet()
            state['phase']='applying';self._save(state)
            try:
                self.switch(state['target'])
                if after_switch is not None:
                    after_switch()
                # Full release updates already install the verified binary;
                # only the legacy Git path may compile. Never hide a bad
                # package by silently substituting an unverified build.
                self.ensure_transfer(allow_build=after_switch is None)
            except (PolicyError, OSError):
                # Restore only when no external edits have appeared.
                if self.clean() in (state['previous'],state['target']):
                    self.switch(state['previous']);self.ensure_transfer();state['phase']='staged';self._save(state)
                raise
            state['phase']='applied';self._save(state);return state
    def rollback(self,expected_target=None):
        with self.lock(), component_lock(self.store,exclusive=True):
            self.require_quiet()
            state=self._state()
            if not state or state['phase'] not in ('applying','applied','rolling-back') or self.clean() not in (state['previous'],state['target']):
                raise PolicyError('No safe rollback available')
            if expected_target is not None and state['target']!=expected_target:raise PolicyError('Rollback target changed; check again')
            self.require_quiet()
            state['phase']='rolling-back';self._save(state)
            self.switch(state['previous'])
            self.ensure_transfer()
            state['phase']='staged';self._save(state);return state

    def last_result(self):
        self.store._directory()
        raw=read(self.result_path)
        if raw is None:return None
        value=obj(raw)
        if value.get('root')!=str(self.root):return None
        return value
    def prepare_ui(self,action,target):
        """Preflight without modifying running source; repeat after GUI exit."""
        if action not in ('apply','rollback') or not SHA.fullmatch(target):raise PolicyError('Invalid maintenance request')
        state=self._state()
        if not state or state['target']!=target:raise PolicyError('Staged version changed')
        allowed=('staged',) if action=='apply' else ('applied','applying','rolling-back')
        if state['phase'] not in allowed:raise PolicyError('No applicable maintenance operation')
        head=self.clean()
        if (action=='apply' and head!=state['previous']) or (action=='rollback' and head not in (state['previous'],state['target'])):
            raise PolicyError('Checkout changed')
        if AgentMonitor(self.store).sessions():raise PolicyError('Close running local MCP hosts first')
        return state
    def launch_ui(self,action,target):
        self.prepare_ui(action,target)
        # Child waits for EOF on the pipe held by the application. No shell,
        # no daemon; bounded wait and no terminal required.
        atomic(self.result_path,dump({'root':str(self.root),'ok':False,'pending':True,'message':'维护操作已提交；完成后重新打开设置查看结果'}),read(self.result_path))
        return subprocess.Popen(['/usr/bin/python3',str(self.root/'bin/liquid-agent'),'maintenance','ui-worker',
            '--action',action,'--target',target],cwd=self.root,stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    def ui_worker(self,action,target,source):
        # Wait for the caller to exit (pipe close). No PID reuse or polling.
        ready,_,_=select.select([source],[],[],20)
        try:
            if not ready or source.read(1)!=b'':raise PolicyError('Application did not exit; no update applied')
            self.prepare_ui(action,target)
            if UUID in self._run(['gnome-extensions','list','--enabled']).splitlines():
                self._run(['gnome-extensions','disable',UUID])
            result=self.apply(target) if action=='apply' else self.rollback(target)
            out={'ok':True,'message':'版本切换完成，请注销并重新登录后启用扩展','phase':result['phase']}
        except (PolicyError,OSError,ValueError) as exc:
            out={'ok':False,'message':str(exc)}
        out['root']=str(self.root)
        atomic(self.result_path,dump(out),read(self.result_path))
        return out
