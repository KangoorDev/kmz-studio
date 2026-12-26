# Building KMZ Studio v148

Use 64-bit Windows with Python 3.11 including Tk. The release was built with Python 3.11.9, PyInstaller 6.22.3, pyinstaller-hooks-contrib 2026.11 and NSIS 3.13 (Unicode). Run these commands in PowerShell from the repository root.

## Run and test

```powershell
python -m unittest -q test_studio test_drawing test_suggestions test_color_selection
python edytor_kmz.py
```

The tests use temporary settings. Starting the editor normally uses your local preferences.

## Create the Windows builds

Install NSIS separately and make makensis.exe available on PATH. Use a clean working directory. The following commands create a sibling dist folder, which is also the default input and output directory of Setup.nsi.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install PyInstaller==6.22.3 pyinstaller-hooks-contrib==2026.11
$src = (Get-Location).Path
$out = Join-Path (Split-Path $src) dist
.\.venv\Scripts\python.exe -m PyInstaller --onefile --noconsole --noupx `
  --name "KMZ Studio v148 Portable" --distpath "$out" `
  --icon "$src/launcher/Studio.ico" --version-file "$src/launcher/version.txt" `
  --add-data "$src/english.json:." --add-data "$src/chrome-extension:chrome-extension" `
  --add-data "$src/launcher/Studio.ico:launcher" --add-data "$src/launcher/Studio.png:launcher" --add-data "$src/licenses:licenses" --add-data "$src/LICENSE:." `
  "$src/edytor_kmz.py"
makensis.exe installer\Setup.nsi
```

The installer packages the same executable under the installed name KMZ Studio.exe. The public release names replace spaces with hyphens. Calculate SHA-256 checksums after naming both files. Publish the two production EXEs, their checksums and a copy of the repository LICENSE as LICENSE.txt.

For an isolated installer test use `makensis.exe /DQA installer\Setup.nsi`. Copy the QA executable to an empty test directory first. It installs under that directory and uses a separate HKCU Software key named KMZStudio-QA-v148. Check that the key does not already exist. Run the test uninstaller afterwards. Never publish QA-Setup.exe.
