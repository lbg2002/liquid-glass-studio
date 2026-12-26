"""Verified Linux release packages for the settings updater. No installer scripts."""
import ctypes
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import tarfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from .maintenance import SHA, UUID, TAG, version
from .policy import PolicyError

BASE = 'https://github.com/lbg2002/liquid-glass-studio/releases/download'
MANIFEST = '.liquid-files.json'
LIMIT = 64 * 1024 * 1024
PREFIX = 'liquid-glass-studio'
SERVICE = 'libexec/liquid-transfer'
MARKER = SERVICE + '.rev'


def package(release):
    tag = release['tag_name']
    if not TAG.fullmatch(tag):
        raise PolicyError('版本标识无效，请重新检查')
    if platform.machine() not in ('amd64', 'x86_64'):
        raise PolicyError('当前处理器没有适用的正式安装包')
    name = 'liquid-shell-' + tag.removeprefix('v') + '.tar.gz'
    asset = next((a for a in release.get('assets', []) if a.get('name') == name), {})
    url = BASE + '/' + tag + '/' + name
    digest = asset.get('digest') or ''
    size = asset.get('size')
    if (asset.get('browser_download_url') != url or asset.get('state') != 'uploaded'
            or not re.fullmatch(r'sha256:[a-f0-9]{64}', digest)
            or type(size) is not int or not 0 < size <= LIMIT):
        raise PolicyError('正式安装包或校验信息尚未就绪，请稍后再试')
    return url, digest[7:], size


def download(release, path, progress):
    url, expected, size = package(release)
    digest = hashlib.sha256()
    start = time.monotonic()
    got = 0
    with urllib.request.urlopen(url, timeout=20) as src, path.open('xb') as dst:
        end = urlparse(src.geturl())
        if end.scheme != 'https' or end.hostname not in (
                'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'):
            raise PolicyError('更新来源异常，已停止安装')
        while block := src.read(131072):
            got += len(block)
            if got > size or time.monotonic() - start > 300:
                raise PolicyError('下载超时或文件大小异常，请重试')
            dst.write(block)
            digest.update(block)
            progress(got / size)
    if got != size or digest.hexdigest() != expected:
        raise PolicyError('安装包校验失败，请重新下载')


def extract(path, destination, tag):
    """Stream only regular files into a private new directory, with bounded expansion."""
    destination.mkdir(mode=0o700)
    total = 0
    with tarfile.open(path, 'r|gz') as archive:
        for count, member in enumerate(archive, 1):
            parts = member.name.rstrip('/').split('/')
            total += member.size
            if (count > 6000 or total > 4 * LIMIT or member.size < 0 or parts[0] != PREFIX
                    or any(p in ('', '.', '..', '.git') for p in parts)
                    or not (member.isdir() or member.isreg())):
                raise PolicyError('安装包目录结构异常')
            if member.isdir():
                continue
            target = destination.joinpath(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as src, target.open('xb') as dst:
                shutil.copyfileobj(src, dst)
            target.chmod(0o755 if member.mode & 0o111 else 0o644)
    metadata = json.loads((destination / 'extension/metadata.json').read_text())
    revision = (destination / MARKER).read_text().strip()
    if (metadata.get('uuid') != UUID or version(metadata.get('version-name')) != version(tag)
            or not SHA.fullmatch(revision) or not os.access(destination / SERVICE, os.X_OK)
            or not os.access(destination / 'bin/liquid-shell', os.X_OK)
            or not (destination / 'app/main.py').is_file()):
        raise PolicyError('安装包与所选版本不一致')
    return revision


def inventory(root):
    items = {}
    for file in root.rglob('*'):
        key = file.relative_to(root).as_posix()
        info = file.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
            raise PolicyError('安装目录含额外链接或特殊文件，请先移出')
        if key in (MANIFEST, 'extension/schemas/gschemas.compiled') or (
                file.parent.name == '__pycache__' and file.suffix == '.pyc'):
            continue
        items[key] = hashlib.sha256(file.read_bytes()).hexdigest()
    return items


def verify_inventory(root):
    manifest = root / MANIFEST
    if not manifest.is_file() or manifest.is_symlink() or manifest.stat().st_size > 2**20:
        raise PolicyError('安装目录缺少文件清单，请先安装一次新版完整包')
    if json.loads(manifest.read_text()) != inventory(root):
        raise PolicyError('安装目录有新增或修改的文件，已保留原文件并停止更新')


def exchange(root, new):
    # Both directories are siblings on one filesystem. No missing-path interval.
    rename = getattr(ctypes.CDLL(None, use_errno=True), 'renameat2', None)
    if not rename or rename(-100, os.fsencode(root), -100, os.fsencode(new), 2) != 0:
        raise PolicyError('无法安全替换安装目录，请检查目录权限和文件系统')


def install_service(root, new, scratch):
    """Install matching service and marker, undo a partial pair on error."""
    libexec = root / 'libexec'
    if libexec.is_symlink():
        raise PolicyError('传输服务目录异常')
    libexec.mkdir(exist_ok=True)
    changes = []
    try:
        for name in (SERVICE, MARKER):
            target = root / name
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise PolicyError('传输服务文件异常')
            backup = scratch / target.name
            if target.exists():
                shutil.copy2(target, backup)
            os.replace(new / name, target)
            changes.append((target, backup))
    except (PolicyError, OSError):
        for target, backup in reversed(changes):
            if backup.exists():
                os.replace(backup, target)
            else:
                target.unlink(missing_ok=True)
        raise


def repair_git_service(root, release, read_head):
    """Supply the binary omitted by older Git-only upgrades, never change source."""
    import tempfile
    tag = 'v' + json.loads((root / 'extension/metadata.json').read_text())['version-name']
    head = read_head()
    if not release or release.get('tag_name') != tag or release.get('target_commitish') != head:
        raise PolicyError('没有匹配当前提交的正式包')
    with tempfile.TemporaryDirectory(dir=root, prefix='.transfer-repair-') as folder:
        scratch = Path(folder)
        archive = scratch / 'package.tar.gz'
        new = scratch / 'verified'
        download(release, archive, lambda fraction: None)
        if extract(archive, new, tag) != head:
            raise PolicyError('传输组件与源码提交不匹配')
        verify_inventory(new)
        if read_head() != head:
            raise PolicyError('源码版本已变化，请重试')
        install_service(root, new, scratch)
