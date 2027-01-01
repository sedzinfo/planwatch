# .SYNOPSIS
# Builds LanWatch.exe, one file that runs on Windows without Python, and puts it in this folder,
# the top folder of the repository. Run it in PowerShell:
#   .\build_exe.ps1                      builds LanWatch.exe
#   .\build_exe.ps1 -SmokeTest           then starts it: the app uses each of its parts once, with
#                                        made-up devices, and closes after a few seconds
#   .\build_exe.ps1 -Python C:\Python313\python.exe
#                                        builds with this Python, not the first of python, py
#                                        and python3 that works
#   .\build_exe.ps1 -CompileBootloader   compiles the start-up code of the .exe (the bootloader)
#                                        instead of using the one that comes with PyInstaller,
#                                        which antivirus programs flag more often, as malware uses
#                                        it too. Needs a C compiler, such as Visual Studio Build
#                                        Tools, and installs PyInstaller again each time
# It needs Python 3.9 or newer with tkinter, and the internet the first time. PyInstaller goes into
# a Python environment of its own in the temp folder (%TEMP%\planwatch-build), with its cache and
# work files, so your Python stays as it is and the next build is quicker. Quit LAN Watch before you
# build it again: it runs on beside the clock when its window is closed. PyInstaller builds for the
# system it runs on: on Linux it makes a program for Linux, LanWatch. Exits 1 when the build or the
# smoke test fails. Started from Explorer (right-click, Run with PowerShell), it waits for Enter
# before its window closes. The build workflow (.github/workflows/build-exe.yml) runs it with
# -CompileBootloader -SmokeTest. It comes from pgpuzzles, and a fix there goes here too.

[CmdletBinding()]
param(
  [string]$Python,
  [switch]$SmokeTest,
  [switch]$CompileBootloader
)

$ErrorActionPreference = 'Stop'

# an empty line, a line of 80 # and the title of the part of the output that follows, as
# Write-Banner in shell_scripts (lib/helpers.ps1) with the empty line its scripts print before it
function Write-Banner([string]$title) {
  Write-Host ''
  Write-Host ('#' * 80)
  Write-Host $title
}

# minutes and seconds since a time, as Get-Duration in shell_scripts
function Get-Duration([datetime]$since) {
  $seconds = [int]((Get-Date) - $since).TotalSeconds
  return '{0}m{1:00}s' -f [math]::Floor($seconds / 60), ($seconds % 60)
}

# the value that a line of Python code gives to `value`, run by a Python command or the path of a
# python.exe, or $null when there is no such program, the code fails or the value is None. Each
# program of that name on the PATH is tried in turn, as the first may be the python.exe of the
# Microsoft Store, which only says how to install Python. The value comes as JSON, which is plain
# ASCII: Windows PowerShell 5.1 reads what a program prints in another code page than the one
# Python writes in, which would garble a path with a Greek or an accented letter. A program that
# fails shows nothing, as it only means that it is not the Python wanted
function Get-PythonValue([string]$command, [string]$code) {
  $ErrorActionPreference = 'SilentlyContinue'
  $PSNativeCommandUseErrorActionPreference = $false
  foreach ($program in @(Get-Command $command -All -CommandType Application -ErrorAction SilentlyContinue)) {
    try {
      $output = @(& $program.Path -c "$code; import json; print(json.dumps({'value': value}))" 2>$null)
      if ($LASTEXITCODE -eq 0 -and $output.Count -gt 0) {
        $value = ($output[-1] | ConvertFrom-Json).value
        if ($null -ne $value) { return $value }
      }
    } catch {}
  }
  return $null
}

# runs a program, with what it prints shown as it comes, and stops the script when it fails.
# Windows PowerShell 5.1 can take what a program writes to stderr for an error, and pip and
# PyInstaller write their progress there, so only the exit code tells a failure
function Invoke-Program([string]$what, [string]$program, [string[]]$arguments) {
  $ErrorActionPreference = 'Continue'
  $PSNativeCommandUseErrorActionPreference = $false
  & $program @arguments
  if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" }
}

# whether the script at this path has a window of its own, which closes as soon as the script
# ends: Explorer started PowerShell to run it (Run with PowerShell). Not in a PowerShell or cmd
# window, nor when another program runs it, such as the build workflow: then another program
# started PowerShell, or its command line does not name this script. As Test-OwnWindow in
# shell_scripts
function Test-OwnWindow([string]$path) {
  if ($env:OS -ne 'Windows_NT' -or -not $path) { return $false }
  $line = [Environment]::CommandLine
  if ($line.IndexOf($path, [StringComparison]::OrdinalIgnoreCase) -lt 0) { return $false }
  # with -NoExit the window stays open anyway, and with -NonInteractive nothing can be asked
  if ($line -match '\s[-/]no(e|ni)') { return $false }
  $parent = (Get-CimInstance Win32_Process -Filter "ProcessId = $PID").ParentProcessId
  return (Get-Process -Id $parent -ErrorAction SilentlyContinue).ProcessName -eq 'explorer'
}

# started from Explorer, the script waits for Enter before its window closes, so that what it did
# can be read, however it ended, as the scripts of shell_scripts do. The wait runs when PowerShell
# exits, after the script
if (Test-OwnWindow $PSCommandPath) {
  $null = Register-EngineEvent -SourceIdentifier PowerShell.Exiting -Action {
    Write-Host ''
    $null = Read-Host 'Press Enter to close this window'
  }
}

$started = Get-Date
$root = $PSScriptRoot
$package = Join-Path $root 'planwatch'
$onWindows = $env:OS -eq 'Windows_NT'
$name = if ($onWindows) { 'LanWatch.exe' } else { 'LanWatch' }
$target = Join-Path $root $name
# PyInstaller takes the path separator, ; on Windows and : elsewhere, between the folders of --paths
$separator = [IO.Path]::PathSeparator
# PyInstaller, its cache and its work files stay in the temp folder: out of the repository, and out
# of OneDrive, which can lock files in the middle of a build
$work = Join-Path ([IO.Path]::GetTempPath()) 'planwatch-build'
$environment = Join-Path $work 'venv'
$environmentPython = if ($onWindows) {
  Join-Path (Join-Path $environment 'Scripts') 'python.exe'
} else {
  Join-Path (Join-Path $environment 'bin') 'python'
}
# how long the smoke test may take: it gives up by itself after a minute
$seconds = 120
$failed = $false

try {
  if ($root.IndexOf($separator) -ge 0) {
    throw "the path of this folder holds a '$separator', which PyInstaller can't take: move the repository to another folder ($root)"
  }
  # LanWatch.exe can't be replaced while it runs: better to say so now than after the build
  if (Test-Path -LiteralPath $target) {
    try { [IO.File]::Open($target, 'Open', 'ReadWrite', 'None').Dispose() }
    catch {
      $reason = if ($_.Exception.InnerException) { $_.Exception.InnerException.Message } else { $_.Exception.Message }
      throw "$name can't be replaced: right-click its icon beside the clock, choose Quit, and run the script again ($reason)"
    }
  }

  Write-Banner 'Python'
  $candidates = if ($Python) { @($Python) } else { @('python', 'py', 'python3') }
  $basePython = $null
  foreach ($candidate in $candidates) {
    $basePython = Get-PythonValue $candidate 'import sys, tkinter; value = sys.executable if sys.version_info >= (3, 9) else None'
    if ($basePython) { break }
  }
  if (-not $basePython) {
    throw "found no Python 3.9 or newer with tkinter ($($candidates -join ', ')): install it from https://www.python.org/downloads/, or give one with -Python"
  }
  Write-Host "Python $(Get-PythonValue $basePython 'import platform; value = platform.python_version()'): $basePython"

  Write-Banner 'PyInstaller'
  # the environment is made again when it doesn't start, or comes from another Python, as after
  # that Python was removed or another one was chosen
  $wanted = Get-PythonValue $basePython 'import sys; value = sys.base_prefix'
  if (-not $wanted) { throw "$basePython doesn't say where it is installed" }
  $found = Get-PythonValue $environmentPython 'import sys, tkinter; value = sys.base_prefix'
  if ($found -ne $wanted) {
    Write-Host "Making a Python environment in $environment"
    Invoke-Program 'Making the Python environment' $basePython @('-m', 'venv', '--clear', $environment)
  }
  $pip = @('-m', 'pip', 'install', '--disable-pip-version-check')
  if ($CompileBootloader) {
    # pip builds PyInstaller from its source, and compiles the bootloader on the way
    $saved = $env:PYINSTALLER_COMPILE_BOOTLOADER
    $env:PYINSTALLER_COMPILE_BOOTLOADER = '1'
    try { Invoke-Program 'Installing PyInstaller' $environmentPython ($pip + @('--force-reinstall', '--no-binary', 'pyinstaller', 'pyinstaller')) }
    finally { $env:PYINSTALLER_COMPILE_BOOTLOADER = $saved }
  } elseif (-not (Get-PythonValue $environmentPython 'import PyInstaller; value = 1')) {
    Invoke-Program 'Installing PyInstaller' $environmentPython ($pip + @('pyinstaller'))
  }
  Write-Host "PyInstaller $(Get-PythonValue $environmentPython 'import PyInstaller; value = PyInstaller.__version__')"

  Write-Banner 'Build'
  $dist = Join-Path $work 'dist'
  $build = Join-Path $work 'pyinstaller'
  $options = @(
    '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--log-level', 'WARN', '--name', 'LanWatch',
    '--paths', $root, '--distpath', $dist, '--workpath', $build, '--specpath', $build
  )
  if ($onWindows) {
    # the icon is drawn by the code of the app, and there is no console window beside the app.
    # Elsewhere there is none anyway, and on macOS --windowed would make an app bundle
    $icon = Join-Path $work 'planwatch.ico'
    Invoke-Program 'Drawing the icon' $environmentPython @((Join-Path $package 'icon.py'), $icon)
    $options += @('--icon', $icon, '--windowed')
  }
  # PyInstaller keeps its cache in the work folder as well: --clean empties it before the build, and
  # the cache of other projects stays as it is
  $saved = $env:PYINSTALLER_CONFIG_DIR
  $env:PYINSTALLER_CONFIG_DIR = Join-Path $work 'cache'
  try { Invoke-Program 'PyInstaller' $environmentPython ($options + @(Join-Path $package '__main__.py')) }
  finally { $env:PYINSTALLER_CONFIG_DIR = $saved }
  # an antivirus program or OneDrive may hold the new file for a moment, so it tries a few times
  for ($attempt = 1; ; $attempt++) {
    try { Move-Item -LiteralPath (Join-Path $dist $name) -Destination $target -Force; break }
    catch { if ($attempt -ge 5) { throw }; Start-Sleep -Seconds 2 }
  }
  Write-Host $target

  if ($SmokeTest) {
    Write-Banner 'Smoke test'
    # the app with made-up devices: it scans nothing, saves nothing and closes by itself. One that is
    # still open after $seconds seconds, such as one that shows an error in a window, is closed and
    # counts as failed
    $process = Start-Process -FilePath $target -ArgumentList '--smoke-test' -PassThru
    # Windows PowerShell 5.1 gives the exit code only if the handle was taken while the program ran
    if ($onWindows) { $null = $process.Handle }
    if ($process.WaitForExit($seconds * 1000)) {
      $process.WaitForExit()
      Write-Host "Exit code $($process.ExitCode)"
      $failed = $process.ExitCode -ne 0
    } else {
      # the .exe unpacks itself and starts a second process: on Windows taskkill closes both, also in
      # Windows PowerShell 5.1, whose Kill() would leave the second one open
      if ($onWindows) { & taskkill.exe /T /F /PID $process.Id *> $null }
      else { try { $process.Kill($true) } catch { try { $process.Kill() } catch {} } }
      Write-Host "Still open after $seconds seconds, closed"
      $failed = $true
    }
  }

  Write-Banner 'Summary'
  $megabytes = [math]::Round((Get-Item -LiteralPath $target).Length / 1MB, 1)
  Write-Host "$name, $($megabytes.ToString([cultureinfo]::InvariantCulture)) MB: $target"
  if (-not $onWindows) { Write-Host 'It is a program for this system, not for Windows: build LanWatch.exe on Windows.' }
  Write-Host "PyInstaller, its cache and its work files: $work (delete the folder to start afresh)"
  if ($SmokeTest) {
    if ($failed) { Write-Host 'The smoke test failed' -ForegroundColor Red } else { Write-Host 'The smoke test passed' -ForegroundColor Green }
  }
  Write-Host "Took $(Get-Duration $started)"
} catch {
  Write-Host "Failed: $($_.Exception.Message)" -ForegroundColor Red
  exit 1
}

# the exit code is given even when all went well: without it, the caller would get that of the
# last program the script ran, which may be a check that failed on purpose
if ($failed) { exit 1 }
exit 0
