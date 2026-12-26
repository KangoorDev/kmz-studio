# KMZ Studio

[![License: MIT](https://img.shields.io/badge/license-MIT-087965.svg)](LICENSE)

A Windows desktop editor for **KMZ, KML and GPX**. Draw routes, organize map layers, and turn separate lines into a continuous ride you can preview before exporting.

**[Download Setup](https://github.com/KangoorDev/kmz-studio/releases/download/v148/KMZ-Studio-v148-Setup.exe)** · **[Download Portable](https://github.com/KangoorDev/kmz-studio/releases/download/v148/KMZ-Studio-v148-Portable.exe)** · [Release notes and checksums](https://github.com/KangoorDev/kmz-studio/releases/tag/v148)

Both builds run on 64-bit Windows with Python included. The interface starts in English. Polish is available in **Settings → Windows and Street View** after restarting.

![KMZ Studio showing a selected section of a sample loop, its elevation profile and map layers](docs/editor.png)

## Choose a build

| Build | How to use it |
| --- | --- |
| **Setup** | Install for your Windows account. Adds a Start menu shortcut, optional desktop shortcut, an **Open with** entry for KMZ files and an uninstaller. Your default map application stays unchanged. |
| **Portable** | Run the EXE directly. No installation step. Settings and caches are still saved in your Windows user profile. |

Both builds are unsigned. The release includes `SHA256SUMS.txt`. To compare a download with the published checksum, run `Get-FileHash .\KMZ-Studio-v148-Setup.exe` in PowerShell from the download folder, substituting the Portable filename if needed.

## Try a loop in a minute

1. Download the [sample KMZ](https://raw.githubusercontent.com/KangoorDev/kmz-studio/main/Examples/Example.kmz) and open it in KMZ Studio.
2. Click a line to highlight it. **Ctrl + click** adds lines to a selection. Use the checkboxes in the table or drag a selection area on the map for larger sets.
3. Choose **Export GPX → Prepare continuous GPX route**. Use the whole map, then choose **Loop**.
4. Select **Simulate ride**. The orange approach is used twice, once on the way out and once on the way back. Review any red sections before saving the GPX.

![Ride preview with a shared approach marked twice and direction arrows along a loop](docs/ride.png)

## Editing a map

### Sort a mixed layer by color

To sort a mixed layer by color, set the layer and search filters and choose **Select by color** below the table. Click one or more colors to check the matching lines. The selection replaces any previous checks. Set a destination under **Lines → Layer** and click **Move to layer**. Clear **Use layer color** first to preserve the original colors.

![Selecting multiple line colors and viewing match counts](docs/select-by-color.png)

### Route tools

- Open multiple maps in tabs and copy lines between them with **Ctrl+C** and **Ctrl+V**.
- Draw manually, follow roads by bike or on foot, or route along lines in a KMZ. Drag points to adjust a route.
- Split a line, join touching lines into one, or group separate pieces without drawing connections between them.
- Match a [GPX track](Examples/Example.gpx) to a reference KMZ, review unmatched sections, add kilometer markers or generate a loop.
- Start with the empty **Neutral** profile. Set up your own layers, routing priorities, suggested names and actions under **Settings → Profiles and layers**. Saving a profile and applying it to a map are separate actions.

### Keep a line’s existing style

In **Settings → Suggestions and actions**, edit a name suggestion. Use **Unchanged** independently for the color, width and destination layer. For example, a suggestion can turn a solid line into a dashed one while keeping its current color, thickness and layer.

## Optional Chrome extension

Drag **View in Street View** to a location on the map. The optional extension manages Chrome window placement and the panorama/map split.

1. Launch KMZ Studio once. Open **Settings → Windows and Street View** and locate the extension folder.
2. In Chrome, open `chrome://extensions` and turn on **Developer mode**.
3. Choose **Load unpacked** and select that folder. On a new installation it is `%LOCALAPPDATA%\KMZ Studio\Street View`.
4. KMZ Studio updates the files at startup. After an update, click **Reload** on the extension card in Chrome.

## Data and development

Map editing is local. Basemaps, place search, road routing, online elevation and Street View use external services. GraphHopper is optional and requires your own API key. [Review services and local data](SERVICES.md).

[Build and test on Windows](installer/BUILD.md) · [Report an issue](https://github.com/KangoorDev/kmz-studio/issues) · [Third-party notices](licenses/)

Please use a small example when reporting issues. Remove personal coordinates, map paths and credentials before sharing files.

## License

KMZ Studio, including its Chrome extension, original source code and Windows builds, is available under the [MIT License](LICENSE). You may use, modify and redistribute it, including commercially. Keep the copyright and permission notices in all copies or substantial portions of the software.

Third-party components retain their [own licenses](licenses/). Map data and online services are subject to their providers' terms.
