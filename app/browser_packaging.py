"""Conservative desktop entry classification, not proof of browser support."""
import shlex
from pathlib import PurePosixPath
NATIVE={
    "browser.chrome":("google-chrome","google-chrome-stable"),
    "page.chrome":("google-chrome","google-chrome-stable"),
    "browser.chromium":("chromium","chromium-browser"),
    "browser.edge":("microsoft-edge","microsoft-edge-stable"),
    "browser.firefox":("firefox",),
}
def classify(adapter,desktop_id,command):
    if adapter not in NATIVE or not isinstance(command,str) or not isinstance(desktop_id,str):return "unknown"
    try:argv=shlex.split(command)
    except ValueError:return "unknown"
    if not argv or len(argv)>128:return "unknown"
    exe=PurePosixPath(argv[0])
    if desktop_id.endswith("_firefox.desktop") or desktop_id.startswith("chromium_") or str(exe).startswith("/snap/") or exe.name=="snap":return "snap"
    if desktop_id.startswith(("org.mozilla.","org.chromium.","com.google.Chrome","com.microsoft.Edge")) or exe.name=="flatpak" or str(exe).startswith("/var/lib/flatpak/"):return "flatpak-candidate"
    if exe.name in NATIVE[adapter]:return "native-candidate"
    return "unknown"
