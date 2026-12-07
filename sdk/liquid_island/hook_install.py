"""Owner-side, reversible lifecycle hook installation. No trust bypass."""
from .integrations import Integrations,read,obj,dump,atomic,check_tree
from .hooks import plan as hook_plan
from .policy import PolicyError

class HookInstall:
    def __init__(self,integrations=None):
        self.m=integrations or Integrations()
        self.store=self.m.store
    def paths(self,host):
        if host not in ('codex','zcode'):raise PolicyError('Hook configuration not verified for this host')
        self.m.paths(host) # custom home and symlink guard
        path=self.m.home/('.codex/hooks.json' if host=='codex' else '.zcode/cli/config.json')
        check_tree(path,self.m.home)
        return path,self.store.root/('.hooks-install-'+host+'.json')
    def status(self,host):
        path,manifest=self.paths(host)
        raw=read(manifest);record=obj(raw) if raw is not None else {}
        return {'host':host,'path':str(path),'managed':raw is not None,'enabled':record.get('enabled') is True,'requiresTrust':host=='codex','renew':'PostToolUse' in record.get('groups',{})}
    def apply(self,host,remove=False,renew=None):
        path,manifest=self.paths(host)
        with self.store._lock():
            raw=read(path);mr=read(manifest);old=obj(mr) if mr is not None else None
            if remove and old is None:return {'ok':True,'changed':False}
            data=obj(raw)
            hooks=data.get('hooks',{})
            if not isinstance(hooks,dict):raise PolicyError('Invalid hooks configuration')
            original_enabled=hooks.get('enabled') if host=='zcode' else None
            events=hooks if host=='codex' else hooks.get('events',{})
            if not isinstance(events,dict):raise PolicyError('Invalid event map')
            renew=bool(old and 'PostToolUse' in old.get('groups',{})) if renew is None else renew
            desired=hook_plan(host,renew=renew)['hooks']
            if host=='zcode':
                if not remove and (hooks.get('enabled') is False or (events and hooks.get('enabled') is not True)):
                    raise PolicyError('Enable existing ZCode Hooks explicitly in host settings first')
                if not remove:hooks['enabled']=True
            if old:
                if old.get('host')!=host or not isinstance(old.get('groups'),dict):raise PolicyError('Invalid hook ownership record')
                for event,groups in old['groups'].items():
                    present=events.get(event,[])
                    if not isinstance(present,list):raise PolicyError('Hook group changed')
                    for group in groups:
                        if present.count(group)!=1:raise PolicyError('Managed hook changed or duplicated; review manually')
                        present.remove(group)
                    if not present:events.pop(event,None)
            if not remove:
                for event,groups in desired.items():
                    present=events.setdefault(event,[])
                    if not isinstance(present,list) or any(group in present for group in groups):
                        raise PolicyError('Existing identical unmanaged hook; review manually')
                    # Do not silently duplicate an earlier manually registered adapter.
                    for group in present:
                        if 'liquid-agent' in str(group) and 'hook' in str(group):raise PolicyError('Existing Liquid hook; review manually')
                    present.extend(groups)
            if host=='zcode':
                if events:hooks['events']=events
                else:hooks.pop('events',None)
                if remove and not events and old.get('enabledWasMissing') and hooks.get('enabled') is True:hooks.pop('enabled')
            if hooks:data['hooks']=hooks
            else:data.pop('hooks',None)
            new=None if remove and old.get('originalMissing') and not data else dump(data)
            record=None if remove else dump({'host':host,'enabled':True,'groups':desired,
                'originalMissing':old.get('originalMissing',False) if old else raw is None,
                'enabledWasMissing':old.get('enabledWasMissing',False) if old else original_enabled is None})
            # If uninstall leaves other hooks, never change their enabled state.
            if raw is not None and raw!=new:
                backup=self.store.root/('.hooks-install-'+host+'.backup')
                atomic(backup,raw,read(backup))
            atomic(path,new,raw)
            try:atomic(manifest,record,mr)
            except BaseException:
                atomic(path,raw,new);raise
            return {'ok':True,'changed':raw!=new or mr!=record,'requiresTrust':host=='codex','requiresRestart':True}
