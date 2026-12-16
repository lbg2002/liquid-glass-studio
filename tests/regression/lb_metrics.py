#!/usr/bin/env python3
"""Opt-in Linux /proc baseline collector. Never reads cmdline, environ or titles.

Explicit role=PID roots only. No desktop mutation. PID and start time are
needed to detect recycling; reports contain no paths or process names.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import time

BASELINE = "6af8e236862a1bf3aeafbed508ea032487d67360"
ROLES = {"shell", "browser", "host", "hub", "service", "collector"}
COUNTERS = {"sources", "actors", "signals", "monitors", "sessions", "pending", "clones"}


def parse_stat(raw):
    # Linux comm may itself include spaces and parentheses.
    end = raw.rfind(")")
    start = raw.find("(")
    if start < 0 or end <= start:
        raise ValueError("invalid stat")
    fields = raw[end+2:].split()
    return {"pid": int(raw[:start].strip()), "ppid": int(fields[1]),
            "ticks": int(fields[11])+int(fields[12]), "start": int(fields[19])}


def parse_memory(raw):
    result = {"pss": None, "rss": None}
    for line in raw.splitlines():
        m = re.fullmatch(r"(Pss|Rss):\s+(\d+)\s+kB\s*", line)
        if m:
            result[m[1].lower()] = int(m[2])*1024
    return result


def read_record(pid, proc=Path("/proc")):
    try:
        d = proc/str(pid)
        row = parse_stat((d/"stat").read_text())
        try:
            row.update(parse_memory((d/"smaps_rollup").read_text()))
        except OSError:
            row.update(pss=None, rss=None)
        # Ensure memory and CPU belong to the same process.
        if parse_stat((d/"stat").read_text())["start"] != row["start"]:
            return None
        return row
    except (OSError, ValueError, IndexError):
        return None


def tree_snapshot(roots, proc=Path("/proc")):
    # Read just stat for discovery; smaps only for explicitly selected trees.
    graph = {}
    for path in proc.iterdir():
        if not path.name.isdecimal():
            continue
        try:
            row = parse_stat((path/"stat").read_text())
            graph[row["pid"]] = row
        except (OSError, ValueError, IndexError):
            continue
    root_pids = set(roots.values())
    result = {}
    for role, root in roots.items():
        members = {root}
        while True:
            added = {pid for pid, row in graph.items()
                     if row["ppid"] in members and pid not in root_pids}
            if added <= members:
                break
            members |= added
        rows = []
        for pid in sorted(members):
            row = read_record(pid, proc)
            if row is not None and graph.get(pid, {}).get("start") == row["start"]:
                rows.append(row)
        result[role] = rows
    return result


def summarize(before, after, seconds, hz):
    if seconds <= 0 or hz <= 0:
        raise ValueError("invalid observation interval")
    result = {}
    for role in sorted(set(before)|set(after)):
        a = {r["pid"]:r for r in before.get(role, [])}
        b = {r["pid"]:r for r in after.get(role, [])}
        same = [pid for pid in a.keys() & b.keys() if a[pid]["start"] == b[pid]["start"]
                and b[pid]["ticks"] >= a[pid]["ticks"]]
        partial = len(same)!=len(a) or len(same)!=len(b) or not same
        ticks = sum(b[pid]["ticks"]-a[pid]["ticks"] for pid in same)
        def memory(key):
            vals = [r.get(key) for r in b.values()]
            return sum(vals) if vals and all(v is not None for v in vals) else None
        result[role] = {"before_count":len(a),"after_count":len(b),
                        "cpu_percent_single_core": None if partial else 100*ticks/hz/seconds,
                        "observed_cpu_lower_bound_percent":100*ticks/hz/seconds if same else None,
                        "pss_bytes":memory("pss"),"rss_bytes":memory("rss"),
                        "process_churn_or_missing":partial,
                        "short_lived_processes":"not captured; use cgroup or child accounting"}
    return result


def safe_counters(path):
    if path is None:
        return {k:None for k in sorted(COUNTERS)}
    raw = json.loads(Path(path).read_text())
    if not isinstance(raw, dict) or set(raw)-COUNTERS or any(type(v) is not int or v<0 for v in raw.values()):
        raise ValueError("only anonymous nonnegative counters accepted")
    return {k:raw.get(k) for k in sorted(COUNTERS)}


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--group", choices=list("ABCDEF"), required=True)
    p.add_argument("--root", action="append", default=[], metavar="ROLE=PID")
    p.add_argument("--seconds", type=float, default=900)
    p.add_argument("--counters-before")
    p.add_argument("--counters-after")
    p.add_argument("--output", required=True)
    a=p.parse_args()
    roots={}
    for item in a.root:
        role,sep,pid=item.partition("=")
        if not sep or role not in ROLES or role in roots or not pid.isdecimal() or int(pid)<=0:
            p.error("invalid or duplicate role=PID")
        roots[role]=int(pid)
    if not roots or len(set(roots.values()))!=len(roots) or not 0.1<=a.seconds<=86400:
        p.error("distinct explicit roots and finite interval required")
    sha=git("rev-parse","HEAD")
    if a.group=="A" and sha!=BASELINE:
        p.error("group A must use the pinned baseline checkout")
    # Counter files are optional user-supplied instrumentation, not invented.
    c0=safe_counters(a.counters_before)
    t0=time.monotonic()
    before=tree_snapshot(roots)
    time.sleep(a.seconds)
    after=tree_snapshot(roots)
    elapsed=time.monotonic()-t0
    c1=safe_counters(a.counters_after)
    report={"group":a.group,"baseline":BASELINE,"candidate":sha,
        "clean":not bool(git("status","--porcelain")),
        "kernel":os.uname().release,"machine":os.uname().machine,
        "elapsed_seconds":elapsed,"clk_tck":os.sysconf("SC_CLK_TCK"),
        "processes":summarize(before,after,elapsed,os.sysconf("SC_CLK_TCK")),
        "identities_before":before,"identities_after":after,
        "counters_before":c0,"counters_after":c1,
        "blocked":["GNOME/Mutter and display metadata: record manually",
                   "short-lived process CPU: use cgroup/accounting",
                   "CPU wakeups, energy, network, visible-frame latency: separate instruments",
                   "collector overhead and paired desktop experiment: separate measurements"]}
    with open(a.output,"x",encoding="utf-8") as f:
        json.dump(report,f,indent=2)
        f.write("\n")


if __name__=="__main__":
    main()
