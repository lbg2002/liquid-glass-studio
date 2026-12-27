#!/usr/bin/python3
"""Build-only root-owned helper review DEB. Never installs/starts anything."""
from pathlib import Path
import argparse
import hashlib
import importlib.util
import os
import shutil
import subprocess
import tempfile

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    base=Path(__file__).resolve().parents[1]
    src=base/"docs/ns-review"
    spec=importlib.util.spec_from_file_location("manifest",src/"privileged_install_guard.py")
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    out=Path(a.output).absolute()
    if out.exists():raise SystemExit("output exists")
    with tempfile.TemporaryDirectory(prefix="liquidsend-p2p-review-build-") as tmp:
        root=Path(tmp);meta=root/"DEBIAN";meta.mkdir()
        (meta/"control").write_text("""Package: liquidsend-native-p2p-experimental
Version: 0.1.0~review4
Section: utils
Priority: optional
Architecture: all
Maintainer: LiquidSend experimental development
Depends: python3, python3-gi, systemd, wpasupplicant, iw, iproute2, busybox, ethtool, python3-cryptography
Description: Disabled-by-default private Wi-Fi Direct helper review prototype
 No service setup, no policy changes, no automatic activation.
 Hardware and privileged watchdog acceptance not yet complete.
 Separate owner-approved measurement mode, unwired GO only with local seat proof. Never a production certificate.
""")
        install=root/"usr/libexec/liquidsend-native-p2p";install.mkdir(parents=True)
        manifest=[]
        for name in sorted(module.FILES):
            source=src/name
            if not source.is_file() or source.is_symlink():raise SystemExit("missing reviewed file")
            dest=install/name;shutil.copyfile(source,dest)
            dest.chmod(0o755 if name in ("helper.py","dhcp_lease_hook.py") else 0o644)
            # Artifact contains only fixed review source and computed hashes.
            manifest.append(hashlib.sha256(dest.read_bytes()).hexdigest()+"  "+name)
        (install/"SHA256SUMS").write_text("\n".join(manifest)+"\n")
        doc=root/"usr/share/doc/liquidsend-native-p2p-experimental";doc.mkdir(parents=True)
        (doc/"README.Debian").write_text(
            "REVIEW BUILD ONLY. Does not install systemd units, policy rules, or enable any service. "
            "Contains a separate L2-measurement entry, not verified on hardware. Do not use for everyday sharing until the independent watchdog, actual single-base P2P "
            "driver behavior and SIGKILL/rollback acceptance have been verified on the owner's hardware. "
            "The fixed helper requires separately approved local owner, exact systemd confinement, "
            "and ownership checks; never run source from a user-writable directory as root.\n")
        for directory in [root,*[d for d in root.rglob("*") if d.is_dir()]]:
            directory.chmod(0o755)
        for f in (meta/"control",install/"SHA256SUMS",doc/"README.Debian"):f.chmod(0o644)
        subprocess.run(["/usr/bin/dpkg-deb","--root-owner-group","--build",str(root),str(out)],check=True)
    print("REVIEW_BUILD_ONLY")
if __name__=="__main__":main()
