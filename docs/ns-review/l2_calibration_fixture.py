"""Offline calibration evidence + independent watchdog lifecycle fixture.
This module NEVER imports or invokes NM, a radio, socket/route config, or
privilege APIs. State is intentionally synthetic; no certificate can be
produced here. It measures parent death, deadline, exact owned cleanup and
noncooperation/failure preservation, not host hardware safety.
"""
import json
import os
from pathlib import Path
import select
import stat
import subprocess
import sys
import time
import uuid

class Blocked(RuntimeError):pass

def need(ok,code):
    if not ok:raise Blocked(code)


class L2Evidence:
    """Independent event collector; retain no network values in reports.
    A real collector must subscribe before any ownership transfer, verify
    sequence continuity and exact physical identity; this fixture proves
    only the aggregation policy on synthetic events.
    """
    def __init__(self,baseline,base_index):
        self.before=baseline
        self.index=base_index
        self.seq=0
        self.started=False;self.finished=False;self.go_witness=False
        self.flags={'continuous':True,'same_data_iface':True,'default_unchanged':True,
                    'no_ra':True,'no_dhcp':True,'p2p_client':False,
                    'restored':False}
    def event(self,seq,kind,value):
        if type(seq) is not int or seq!=self.seq+1:self.flags['continuous']=False
        self.seq=seq
        if kind=='capture_start':
            if self.started or seq!=1 or value is not True:self.flags['continuous']=False
            self.started=value is True
        elif kind=='capture_end':
            if not self.started or self.finished or value is not True:self.flags['continuous']=False
            self.finished=value is True
        elif kind=='go_witness':
            if type(value) is dict and value=={'ra':False,'dhcp':False,'isolated':True}:
                self.go_witness=True
            else:self.flags['no_ra']=False;self.flags['no_dhcp']=False
        elif kind=='data_link':
            if value!=self.index:self.flags['same_data_iface']=False
        elif kind=='default_route':
            if value!=self.before['default']:self.flags['default_unchanged']=False
        elif kind=='ra_ingress':self.flags['no_ra']=False
        elif kind=='dhcp_packet':self.flags['no_dhcp']=False
        elif kind=='group':
            if value=={'ifindex':self.index,'role':'client','wpa':'COMPLETED'}:
                self.flags['p2p_client']=True
            else:self.flags['same_data_iface']=False
        elif kind=='restore':
            self.flags['restored']=value==self.before
        else:self.flags['continuous']=False
    def report(self):
        # A report can show the observed criteria for a controlled fixture but
        # never promote this synthetic or RA-silent experiment to certification.
        result=dict(self.flags)
        # Silence without two capture boundaries and an independent GO-side
        # witness is unknown, never an affirmative absence claim.
        result['continuous']=result['continuous'] and self.started and self.finished
        if not result['continuous'] or not self.go_witness:
            result['no_ra']=False;result['no_dhcp']=False
        return dict(result,measurement_only=True,production_certified=False)


def _directory(path):
    p=Path(path)
    s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and
         s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o700 and
         p.name.startswith('l2fixture-'),'FixtureDir')
    return p

def _write(path,obj):
    tmp=path.with_name(path.name+'.'+uuid.uuid4().hex)
    fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        raw=json.dumps(obj,separators=(',',':'),sort_keys=True).encode()
        need(len(raw)<=4096,'FixtureShape')
        need(os.write(fd,raw)==len(raw),'FixtureWrite');os.fsync(fd)
    finally:os.close(fd)
    os.replace(tmp,path)
    d=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(d)
    finally:os.close(d)

def _read(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        st=os.fstat(fd)
        need(st.st_uid==os.geteuid() and stat.S_ISREG(st.st_mode) and
             stat.S_IMODE(st.st_mode)==0o600 and st.st_nlink==1 and 0<st.st_size<=4096,'FixtureFile')
        return json.loads(os.read(fd,4097))
    finally:os.close(fd)


def watchdog(directory,readfd,token,deadline):
    p=_directory(directory)
    need(type(token) is str and len(token)==32,'FixtureOwner')
    need(time.monotonic()<deadline<=time.monotonic()+6,'FixtureDeadline')
    plan=_read(p/'plan')
    need(plan['owner']==token,'FixtureOwner')
    _write(p/'armed',{'ready':True})
    reason='deadline'
    left=max(0,deadline-time.monotonic())
    if select.select([readfd],[],[],left)[0]:
        data=os.read(readfd,1)
        reason='parent_death' if not data else 'normal'
    # Restore only exact expected own staged state. Foreign drift/refused
    # ownership leaves state untouched and reports unresolved cleanup.
    outcome=False
    try:
        current=_read(p/'state')
        if current==plan['baseline']:
            outcome=True
        elif current==plan['owned'] and current.get('owner')==token:
            _write(p/'state',plan['baseline'])
            outcome=_read(p/'state')==plan['baseline']
    finally:_write(p/'result',{'reason':reason,'restored':outcome,'measurement_only':True})


def fixture_parent(directory,mode):
    p=_directory(directory)
    token=uuid.uuid4().hex
    baseline={'owner':None,'data_index':10,'default':'fixture-default','v6':'fixture-original'}
    owned={'owner':token,'data_index':10,'default':'fixture-default','v6':'fixture-disabled'}
    _write(p/'state',baseline)
    _write(p/'plan',{'owner':token,'baseline':baseline,'owned':owned})
    r,w=os.pipe()
    # Separate process, independent deadline. No real host network I/O.
    child=subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),'watchdog',str(p),str(r),token,
                    str(time.monotonic()+1.75)],pass_fds=(r,),start_new_session=True,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    os.close(r)
    try:
        until=time.monotonic()+1
        while not (p/'armed').exists() and time.monotonic()<until:time.sleep(.01)
        need((p/'armed').exists(),'FixtureWatchdogMissing')
        _write(p/'state',owned)
        if mode=='foreign':_write(p/'state',dict(owned,default='fixture-foreign'))
        _write(p/'parent-ready',{'ready':True})
        if mode=='normal':
            os.write(w,b'Q')
        else:
            # Parent stays alive beyond watchdog deadline: test may kill it.
            time.sleep(2.5)
        child.wait(timeout=3)
    finally:os.close(w)


if __name__=='__main__':
    if len(sys.argv)==6 and sys.argv[1]=='watchdog':
        watchdog(sys.argv[2],int(sys.argv[3]),sys.argv[4],float(sys.argv[5]))
    elif len(sys.argv)==4 and sys.argv[1]=='parent':
        fixture_parent(sys.argv[2],sys.argv[3])
    else:raise SystemExit(2)
