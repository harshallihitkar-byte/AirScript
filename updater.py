"""AirScript auto-updater: check GitHub releases, download, stage, install.

The repo (harshallihitkar-byte/AirScript) is public, so releases are
visible without any token. If access is refused it fails gracefully and
the manual unzip-replace route still works.
"""
import glob, json, os, re, shutil, subprocess, sys, urllib.error
import urllib.request, zipfile

from core import VERSION_FIRST_BUILD, VERSION_YEAR, version_label

REPO = "harshallihitkar-byte/AirScript"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_NAME = "AirScript-Windows.zip"
PRESERVE = ("config.json", "airscript.log")  # never overwritten by an update


class UpdateError(Exception):
    pass


class UpdateAccessError(UpdateError):
    """GitHub refused the release check/download."""


def parse_build_number(tag):
    """Release tag -> internal build number, or None.

    '2026.01' -> 21 (current tag scheme; the workflow tags releases
    with the display version from core.APP_VERSION, e.g. '2026.16').
    Legacy 'build-21' -> 21 tags are still accepted so older releases
    (build-21..build-35 = 2026.01..2026.15) keep working, and a
    leading 'v' is tolerated. Comparison always uses the internal
    build number, never the display string."""
    text = str(tag or "").strip()
    m = re.fullmatch(r"build-(\d+)", text)
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"v?(\d{4})\.(\d+)", text)
    if m and int(m.group(1)) == VERSION_YEAR and int(m.group(2)) >= 1:
        return VERSION_FIRST_BUILD + int(m.group(2)) - 1
    return None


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
        "version": version_label(build),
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


def cleanup_old_backups(base_dir):
    """Delete leftover '<folder>.backup-buildN' folders beside the app.

    Updates no longer create backups (every version is on GitHub, so a
    local copy only piles up in Downloads), but installs updating FROM
    an older build still have the folders that build's installer made
    -- including the one made while installing this version. Only
    exact sibling directories with a numeric build suffix are removed.
    Returns the list of folders deleted."""
    base_dir = os.path.abspath(str(base_dir))
    removed = []
    for path in sorted(glob.glob(glob.escape(base_dir) + ".backup-build*")):
        suffix = path[len(base_dir) + len(".backup-build"):]
        if not suffix.isdigit() or not os.path.isdir(path):
            continue
        try:
            shutil.rmtree(path)
            removed.append(path)
        except OSError:
            pass
    return removed


def _bat_value(value):
    """Escape a literal path for a batch file: % must be doubled or cmd
    will treat it as a variable reference."""
    return str(value).replace("%", "%%")


def build_install_script(base_dir, staging_dir, current_build, pid):
    """cmd/batch script run AFTER AirScript exits (exe locked while
    running). Returns the script text.

    Why batch, not PowerShell (build-13): on Harshal's PC the hidden
    PowerShell installer never started at all -- no %TEMP% log was ever
    created, so execution policy / antivirus silently blocked
    `powershell -ExecutionPolicy Bypass -WindowStyle Hidden`. cmd.exe
    batch files are not subject to PowerShell execution policy. The
    installer console is hidden (2026.19, Harshal asked for no command
    prompt; CREATE_NO_WINDOW + SW_HIDE -- hiding cmd is not the old
    PowerShell problem, which was execution policy) and it logs to
    airscript-update.log IN THE APP FOLDER, where it can be found.
    launch_installer also writes the first log line from Python before
    starting cmd, so the log exists even if cmd itself fails to start.

    No backup folder (2026.02): every version is on GitHub, so backing
    up the whole install only piled up .backup-buildN folders in
    Downloads. Preserved user files (config.json, airscript.log) are
    simply excluded from the copy with robocopy /XF, so the update
    never overwrites them; leftover backup folders from older builds
    are deleted. Steps: wait for the app pid to exit, force-copy new
    build (robocopy /IS /IT, capped retries), verify installed exe
    SHA256 == staged exe (certutil), on mismatch kill leftover
    AirScript processes and retry once. If it still fails, the log
    says so and a manual unzip-replace from GitHub is the fallback.
    """
    base = _bat_value(base_dir)
    staging = _bat_value(staging_dir)
    exclude = " ".join(PRESERVE + ("airscript-update.log",
                                    "airscript-updater.bat"))
    script = f"""@echo off
setlocal EnableExtensions
title AirScript Update
set "BASE={base}"
set "STAGING={staging}"
set "LOG=%BASE%\\airscript-update.log"
set "PID={int(pid)}"
call :log installer start base="%BASE%" staging="%STAGING%" pid=%PID%
echo Updating AirScript - please wait...
rem wait up to ~15s for AirScript to exit so exe/DLLs unlock
set /a TRIES=0
:waitloop
tasklist /FI "PID eq %PID%" /NH 2>nul | findstr /C:" %PID% " >nul
if errorlevel 1 goto exited
set /a TRIES+=1
if %TRIES% GEQ 30 goto exited
timeout /t 1 /nobreak >nul
goto waitloop
:exited
call :log app exited or wait timed out after %TRIES% tries
rem no backup folder: all versions are on GitHub. Delete leftovers
rem from older installers so they stop piling up beside the app.
for /d %%D in ("%BASE%.backup-build*") do rmdir /s /q "%%D"
call :log old backup folders removed
rem install new build over the top; /IS /IT force-copy same/tweaked
rem files, /XF keeps the user's config/log/updater files untouched
robocopy "%STAGING%" "%BASE%" /E /IS /IT /R:2 /W:1 /XF {exclude} /NFL /NDL /NJH /NJS /NP >> "%LOG%" 2>&1
set COPYCODE=%ERRORLEVEL%
call :log install robocopy exit=%COPYCODE%
call :verify
if "%VERIFIED%"=="1" goto verified
call :log verify failed, killing leftover AirScript and retrying copy
taskkill /IM AirScript.exe /F >> "%LOG%" 2>&1
timeout /t 1 /nobreak >nul
robocopy "%STAGING%" "%BASE%" /E /IS /IT /R:2 /W:1 /XF {exclude} /NFL /NDL /NJH /NJS /NP >> "%LOG%" 2>&1
call :log retry robocopy exit=%ERRORLEVEL%
call :verify
if "%VERIFIED%"=="1" goto verified
call :log install FAILED - download the zip from GitHub and replace the folder manually
goto restart
:verified
call :log install verified: exe hash matches staged build
:restart
rmdir /s /q "%STAGING%" 2>nul
call :log restarting AirScript
echo Update finished. Restarting AirScript...
cd /d "%BASE%"
start "" "%BASE%\\AirScript.exe"
exit /b 0

:verify
set VERIFIED=0
set STAGEDHASH=
set INSTALLEDHASH=
for /f "skip=1 tokens=*" %%H in ('certutil -hashfile "%STAGING%\\AirScript.exe" SHA256 2^>nul') do if not defined STAGEDHASH set "STAGEDHASH=%%H"
for /f "skip=1 tokens=*" %%H in ('certutil -hashfile "%BASE%\\AirScript.exe" SHA256 2^>nul') do if not defined INSTALLEDHASH set "INSTALLEDHASH=%%H"
set "STAGEDHASH=%STAGEDHASH: =%"
set "INSTALLEDHASH=%INSTALLEDHASH: =%"
call :log staged hash=%STAGEDHASH% installed hash=%INSTALLEDHASH%
if defined STAGEDHASH if /i "%STAGEDHASH%"=="%INSTALLEDHASH%" set VERIFIED=1
exit /b 0

:log
echo %DATE% %TIME% %* >> "%LOG%"
exit /b 0
"""
    return script


def installer_command(bat_path):
    """Command that runs the batch installer directly (no `start`,
    which would open a visible/minimised console window)."""
    return ["cmd.exe", "/c", bat_path]


def installer_popen_kwargs(base_dir):
    """Popen kwargs that run the installer with NO command-prompt
    window at all: CREATE_NO_WINDOW (no console is created, so the
    batch file and its robocopy/taskkill/certutil children cannot
    flash a prompt either), SW_HIDE as belt-and-braces, stdio to
    DEVNULL, and a new process group so quitting AirScript right
    after launch cannot take the installer down with it. The batch
    script still logs every step to airscript-update.log."""
    create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    new_process_group = getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    kwargs = {
        "cwd": base_dir,
        "close_fds": True,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "creationflags": create_no_window | new_process_group,
    }
    if sys.platform == "win32":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = subprocess.SW_HIDE
        kwargs["startupinfo"] = startupinfo
    return kwargs


def launch_installer(base_dir, staging_dir, current_build):
    """Write + start the batch installer. Caller must then quit
    AirScript promptly so the script can replace files and restart it.
    The batch file and log live in the app folder (visible, findable);
    the first log line is written here, before cmd starts, so a log
    exists even if launching cmd fails."""
    if sys.platform != "win32":
        raise UpdateError("Auto-install is Windows-only.")
    script = build_install_script(
        base_dir, staging_dir, current_build, os.getpid())
    log_path = os.path.join(base_dir, "airscript-update.log")
    bat_path = os.path.join(base_dir, "airscript-updater.bat")
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"launching batch installer {bat_path} "
                f"(from build-{current_build})\n")
    with open(bat_path, "w", encoding="ascii", errors="replace",
              newline="\r\n") as f:
        f.write(script)
    # No command-prompt window (2026.19): CREATE_NO_WINDOW + SW_HIDE.
    # The first log line above is already written, and the batch
    # script logs each step, so a failure is still diagnosable from
    # airscript-update.log even though nothing is shown.
    subprocess.Popen(installer_command(bat_path),
                     **installer_popen_kwargs(base_dir))
