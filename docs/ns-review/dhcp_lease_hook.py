#!/usr/bin/python3 -I
"""udhcpc hook, deliberately never runs a networking command.
Only the bound event passes fixed lease fields to a private inherited pipe.
No lease values in stdout, stderr or files.
"""
import os
import stat
import sys
import socket
import ipaddress
import struct

def encode(env, event, lookup=socket.if_nametoindex):
    if event!='bound':return None
    try:
        name=env['NS01_DHCP_IFACE']
        if env['interface']!=name or lookup(name)!=int(env['NS01_DHCP_INDEX']):return None
        ip=ipaddress.IPv4Address(env['ip'])
        mask=ipaddress.IPv4Address(env['subnet'])
        routers=env['router'].split()
        if len(routers)!=1:return None
        router=ipaddress.IPv4Address(routers[0])
        server=ipaddress.IPv4Address(env['serverid'])
        if not env['lease'].isascii() or not env['lease'].isdigit():return None
        seconds=int(env['lease'])
        return struct.pack('!4s4s4s4sI',ip.packed,mask.packed,router.packed,server.packed,seconds)
    except Exception:return None

def main():
    # Non-bound lifecycle events are no-ops, not network mutations.
    if len(sys.argv)!=2 or sys.argv[1]!='bound':return 0
    raw=encode(os.environ,sys.argv[1])
    if raw is None:return 2
    try:
        fd=int(os.environ['NS01_DHCP_FD'])
        if fd<3 or not stat.S_ISFIFO(os.fstat(fd).st_mode):return 2
        return 0 if os.write(fd,raw)==len(raw) else 2
    except Exception:return 2

if __name__=='__main__':raise SystemExit(main())
