"""AirScript auto-updater: check GitHub releases, download, stage, install.

The repo (harshallihitkar-byte/AirScript) is public, so releases are
visible without any token. If access is refused it fails gracefully and
the manual unzip-replace route still works.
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
    """GitHub refused the release check/download."""


def parse_build_number(tag):
    """'build-7' -> 7, anything else -> None."""
    m = re.fullmatch(r"build-(\d+)", str(tag or "").strip())
    return int(m.group(1)) if m else None


def select_asset(release):
    for asset in (release or {}).get("assets", []):
        if asset.get("name") == ASSET_NAME:
            return asset
    return None


def _request(url, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={
        "Accept": accept,
        "User-Agent": "AirScript-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    return req


def check_latest(current_build, timeout=15):
    """Return dict(build, tag, asset_url, asset_size, html_url, newer).
    Raises UpdateAccessError on 401/403/404."""
    try:
        with urllib.request.urlopen(_request(API_LATEST),
                                    timeout=timeout) as resp:
            release = json.load(resp)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise UpdateAccessError(
                "GitHub would not show the release. "
                "Update manually from the releases page.") from e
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
        "asset_api_url": asset.get("url"),
        "asset_size": asset.get("size", 0),
        "html_url": release.get("html_url", ""),
        "newer": build > int(current_build),
    }


def download_asset(info, dest_path, progress=None, timeout=60):
    """Download the release zip via the API asset URL."""
    req = _request(info["asset_api_url"],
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
                "GitHub refused the download.") from e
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


def _ps_quote(value):
    """Single-quote a path for PowerShell (double embedded quotes)."""
    return "'" + str(value).replace("'", "''") + "'"


def build_install_script(base_dir, staging_dir, current_build, pid):
    """PowerShell script run AFTER AirScript exits (exe is locked while
    running): wait/kill leftover processes at the exact install path,
    back up, force-copy new files, verify the installed exe hash matches
    the staged exe, restore preserved config/log, restart, clean staging.
    Returns (script_text, backup_dir).

    Build-7/8 bug (install loop): robocopy defaults retry locked files
    1,000,000 times at 30s intervals and may skip files it judges "same",
    so a still-running/tray AirScript (or same-size exe) made the hidden
    installer hang or silently keep the old build, with no log. Hence
    /R:2 /W:1 /IS /IT, exact-path process kill, hash verification, and a
    log at %TEMP%\airscript-update.log.
    """
    backup_dir = f"{base_dir}.backup-build{current_build}"
    preserve = ", ".join(_ps_quote(name) for name in PRESERVE)
    script = f"""$ErrorActionPreference = 'Continue'
$base = {_ps_quote(base_dir)}
$staging = {_ps_quote(staging_dir)}
$backup = {_ps_quote(backup_dir)}
$preserve = @({preserve})
$log = Join-Path $env:TEMP 'airscript-update.log'
function Log($m) {{ "$(Get-Date -Format o) $m" | Out-File $log -Append -Encoding utf8 }}
Log "installer start base=$base staging=$staging pid={int(pid)}"
# wait briefly for AirScript to exit so its exe/DLLs unlock, then kill
# any leftover process running from this exact install path (tray copy)
for ($i = 0; $i -lt 30; $i++) {{
  if (-not (Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue)) {{ break }}
  Start-Sleep -Milliseconds 500
}}
$exePath = Join-Path $base 'AirScript.exe'
Get-Process -Name 'AirScript' -ErrorAction SilentlyContinue | Where-Object {{
  try {{ $_.Path -eq $exePath }} catch {{ $false }}
}} | ForEach-Object {{ Log "killing leftover pid=$($_.Id)"; Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }}
Start-Sleep -Milliseconds 800
# save user files, then back up the whole current install
$saved = @{{}}
foreach ($name in $preserve) {{
  $p = Join-Path $base $name
  if (Test-Path $p) {{ $saved[$name] = [IO.File]::ReadAllBytes($p) }}
}}
if (Test-Path $backup) {{ Remove-Item $backup -Recurse -Force -ErrorAction SilentlyContinue }}
robocopy $base $backup /E /R:2 /W:1 /NFL /NDL /NJH /NJS /NP >> $log 2>&1
Log "backup robocopy exit=$LASTEXITCODE"
# install new build over the top: /IS /IT force-copy same/tweaked files
robocopy $staging $base /E /IS /IT /R:2 /W:1 /NFL /NDL /NJH /NJS /NP >> $log 2>&1
$copyCode = $LASTEXITCODE
Log "install robocopy exit=$copyCode"
# verify: installed exe must byte-match the staged exe (it embeds the
# build number, so a match proves the new version actually landed)
$stagedHash = (Get-FileHash (Join-Path $staging 'AirScript.exe') -Algorithm SHA256).Hash
$installedHash = (Get-FileHash $exePath -Algorithm SHA256 -ErrorAction SilentlyContinue).Hash
if ($copyCode -ge 8 -or $installedHash -ne $stagedHash) {{
  Log "verify failed (copy=$copyCode hash match=$($installedHash -eq $stagedHash)); retrying with Copy-Item"
  Get-Process -Name 'AirScript' -ErrorAction SilentlyContinue | Where-Object {{
    try {{ $_.Path -eq $exePath }} catch {{ $false }}
  }} | ForEach-Object {{ Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue }}
  Start-Sleep -Milliseconds 500
  Copy-Item (Join-Path $staging '*') $base -Recurse -Force -ErrorAction Continue
  $installedHash = (Get-FileHash $exePath -Algorithm SHA256 -ErrorAction SilentlyContinue).Hash
}}
if ($installedHash -ne $stagedHash) {{
  Log "install FAILED, rolling back from $backup"
  robocopy $backup $base /E /IS /IT /R:2 /W:1 /NFL /NDL /NJH /NJS /NP >> $log 2>&1
  Log "rollback robocopy exit=$LASTEXITCODE"
}} else {{
  Log "install verified: exe hash matches staged build"
}}
# restore preserved user files (config incl. vocabulary, log)
foreach ($name in $saved.Keys) {{
  [IO.File]::WriteAllBytes((Join-Path $base $name), $saved[$name])
}}
Remove-Item $staging -Recurse -Force -ErrorAction SilentlyContinue
Log "restarting $exePath"
Start-Process $exePath -WorkingDirectory $base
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
    with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
        f.write(script)
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-WindowStyle", "Hidden", "-File", script_path],
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0),
        close_fds=True)
    return backup_dir
