"""AirScript auto-updater: check GitHub releases, download, stage, install.

Private-repo reality: harshallihitkar-byte/AirScript is private, so the
unauthenticated GitHub API returns 404. The updater therefore works only
when the user saves a fine-grained, read-only token (Contents: read, this
repo only) in the app, or if the repo is later made public. No token is
ever bundled with the app. Without access it fails gracefully and the
manual unzip-replace route still works.
"""
import json, os, re, shutil, subprocess, sys, tempfile, urllib.error
import urllib.request, zipfile

REPO = "harshallihitkar-byte/AirScript"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_NAME = "AirScript-Windows.zip"
PRESERVE = ("config.json", "airscript.log")  # never overwritten by an update


class UpdateError(Exception):
    pass


class UpdateAccessError(UpdateError):
    """GitHub refused: private repo and no/invalid token."""


def parse_build_number(tag):
    """'build-7' -> 7, anything else -> None."""
    m = re.fullmatch(r"build-(\d+)", str(tag or "").strip())
    return int(m.group(1)) if m else None


def select_asset(release):
    for asset in (release or {}).get("assets", []):
        if asset.get("name") == ASSET_NAME:
            return asset
    return None


def _request(url, token="", accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={
        "Accept": accept,
        "User-Agent": "AirScript-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    return req


def check_latest(current_build, token="", timeout=15):
    """Return dict(build, tag, asset_url, asset_size, html_url, newer).
    Raises UpdateAccessError on 401/403/404 (private repo / bad token)."""
    try:
        with urllib.request.urlopen(_request(API_LATEST, token),
                                    timeout=timeout) as resp:
            release = json.load(resp)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise UpdateAccessError(
                "GitHub would not show the release (private repo). "
                "Save a read-only token below, or update manually.") from e
        raise UpdateError(f"GitHub check failed (HTTP {e.code}).") from e
    except Exception as e:
        raise UpdateError(f"Could not reach GitHub: {e}") from e
    build = parse_build_number(release.get("tag_name"))
    asset = select_asset(release)
    if build is None or asset is None:
        raise UpdateError("Latest release has no AirScript-Windows.zip asset.")
    return {
        "build": build,
        "tag": release.get("tag_name"),
        "asset_api_url": asset.get("url"),          # works with token auth
        "asset_size": asset.get("size", 0),
        "html_url": release.get("html_url", ""),
        "newer": build > int(current_build),
    }


def download_asset(info, token, dest_path, progress=None, timeout=60):
    """Download the release zip via the API asset URL (token-safe)."""
    req = _request(info["asset_api_url"], token,
                   accept="application/octet-stream")
    total = info.get("asset_size") or 0
    done = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, \
                open(dest_path, "wb") as out:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(min(100, done * 100 // total))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise UpdateAccessError(
                "GitHub refused the download (private repo / token).") from e
        raise UpdateError(f"Download failed (HTTP {e.code}).") from e
    except Exception as e:
        raise UpdateError(f"Download failed: {e}") from e
    if total and done != total:
        raise UpdateError(f"Download incomplete ({done} of {total} bytes).")
    return dest_path


def _safe_members(zf):
    """Reject zip entries that escape the staging folder (zip-slip)."""
    for name in zf.namelist():
        norm = name.replace("\\", "/")
        if norm.startswith("/") or ".." in norm.split("/"):
            raise UpdateError(f"Unsafe path in update zip: {name!r}")
    return zf.namelist()


def stage_zip(zip_path, staging_dir):
    """Extract and validate: AirScript.exe must be at the zip root
    (workflow zips dist/AirScript/*). Returns staging_dir."""
    os.makedirs(staging_dir, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            _safe_members(zf)
            zf.extractall(staging_dir)
    except zipfile.BadZipFile as e:
        raise UpdateError("Downloaded file is not a valid zip.") from e
    if not os.path.isfile(os.path.join(staging_dir, "AirScript.exe")):
        raise UpdateError("Update zip has no AirScript.exe; not installing.")
    return staging_dir


def build_install_script(base_dir, staging_dir, current_build, pid):
    """PowerShell script run AFTER AirScript exits (exe is locked while
    running): wait for pid, back up current folder, copy new files over,
    restore preserved config/log, restart, clean staging.
    Returns (script_text, backup_dir)."""
    backup_dir = f"{base_dir}.backup-build{current_build}"
    preserve = ", ".join(f"'{name}'" for name in PRESERVE)
    script = f"""$ErrorActionPreference = 'Continue'
$base = '{base_dir}'
$staging = '{staging_dir}'
$backup = '{backup_dir}'
$preserve = @({preserve})
# wait for AirScript to exit so its exe is unlocked
for ($i = 0; $i -lt 120; $i++) {{
  if (-not (Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue)) {{ break }}
  Start-Sleep -Milliseconds 500
}}
Start-Sleep -Milliseconds 500
# save user files, then back up the whole current install
$saved = @{{}}
foreach ($name in $preserve) {{
  $p = Join-Path $base $name
  if (Test-Path $p) {{ $saved[$name] = [IO.File]::ReadAllBytes($p) }}
}}
if (Test-Path $backup) {{ Remove-Item $backup -Recurse -Force }}
robocopy $base $backup /E /NFL /NDL /NJH /NJS | Out-Null
# install new build over the top
robocopy $staging $base /E /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) {{
  # copy failed: roll back from backup
  robocopy $backup $base /E /NFL /NDL /NJH /NJS | Out-Null
}}
# restore preserved user files (config incl. vocabulary/token, log)
foreach ($name in $saved.Keys) {{
  [IO.File]::WriteAllBytes((Join-Path $base $name), $saved[$name])
}}
Remove-Item $staging -Recurse -Force -ErrorAction SilentlyContinue
Start-Process (Join-Path $base 'AirScript.exe') -WorkingDirectory $base
"""
    return script, backup_dir


def launch_installer(base_dir, staging_dir, current_build):
    """Write + start the detached install script. Caller must then quit
    AirScript promptly so the script can replace files and restart it."""
    if sys.platform != "win32":
        raise UpdateError("Auto-install is Windows-only.")
    script, backup_dir = build_install_script(
        base_dir, staging_dir, current_build, os.getpid())
    fd, script_path = tempfile.mkstemp(prefix="airscript-update-",
                                       suffix=".ps1")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(script)
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-WindowStyle", "Hidden", "-File", script_path],
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0),
        close_fds=True)
    return backup_dir
