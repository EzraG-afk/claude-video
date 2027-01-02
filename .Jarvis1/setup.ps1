# Sets up Jarvis on Windows (ARM or Intel/AMD). Safe to run again.
# Everything goes in the .Jarvis1 folder in your user folder, plus one Desktop shortcut.
& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'  # makes downloads much faster
    [Net.ServicePointManager]::SecurityProtocol = 'Tls12'
    $source = 'https://raw.githubusercontent.com/EzraG-afk/claude-video/claude/sharp-thompson-w0nfka/.Jarvis1'
    $folder = Join-Path $env:USERPROFILE '.Jarvis1'
    $runtime = Join-Path $folder '.runtime'

    function Run($program) {
        & $program @args
        if ($LASTEXITCODE) { throw "Setup stopped: $(Split-Path $program -Leaf) failed. Scroll up to see why." }
    }

    # Read the real processor type, even from an emulated PowerShell window.
    $chip = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment').PROCESSOR_ARCHITECTURE
    $arch = if ($chip -eq 'ARM64') { 'aarch64' } else { 'x86_64' }

    Write-Host "1/4  Getting Jarvis and Python ($arch)..."
    New-Item -ItemType Directory -Force $runtime | Out-Null
    foreach ($file in 'jarvis.py', 'requirements.txt', 'README.md', 'PROMPT.md', '.gitignore') {
        Invoke-WebRequest -UseBasicParsing "$source/$file" -OutFile (Join-Path $folder $file)
    }
    $uv = Join-Path $runtime 'uv.exe'
    if (-not (Test-Path $uv)) {
        $zip = Join-Path $runtime 'uv.zip'
        Invoke-WebRequest -UseBasicParsing "https://github.com/astral-sh/uv/releases/download/0.11.32/uv-$arch-pc-windows-msvc.zip" -OutFile $zip
        Run "$env:SystemRoot\System32\tar.exe" -xf $zip -C $runtime
        Remove-Item $zip
    }
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $runtime 'pythons'
    $venv = Join-Path $runtime 'venv'
    Run $uv venv --quiet --allow-existing --managed-python --python "cpython-3.12-windows-$arch-none" $venv
    $python = Join-Path $venv 'Scripts\python.exe'

    Write-Host '2/4  Getting the speech and tray packages...'
    Run $uv pip install --quiet --python $python --only-binary :all: -r (Join-Path $folder 'requirements.txt')

    Write-Host '3/4  Getting the speech model (about 500 MB, once)...'
    $env:JARVIS_HOME = $folder
    Run $python -c "import os, sys; sys.path.insert(0, os.environ['JARVIS_HOME']); import jarvis; jarvis.load_microsoft_dlls(); from faster_whisper import download_model; download_model('small.en', output_dir=str(jarvis.MODEL)); jarvis.Brain().load(); jarvis.draw('Ready').save(str(jarvis.HOME / 'jarvis.ico'))"

    Write-Host '4/4  Making the Jarvis shortcut...'
    $shell = New-Object -ComObject WScript.Shell
    foreach ($place in $folder, [Environment]::GetFolderPath('Desktop')) {
        $link = $shell.CreateShortcut((Join-Path $place 'Jarvis.lnk'))
        $link.TargetPath = Join-Path $venv 'Scripts\pythonw.exe'
        $link.Arguments = '"' + (Join-Path $folder 'jarvis.py') + '"'
        $link.WorkingDirectory = $folder
        $link.IconLocation = Join-Path $folder 'jarvis.ico'
        $link.Save()
    }

    Write-Host ''
    Write-Host 'Done. Double-click Jarvis on your Desktop to start it.' -ForegroundColor Green
}
