[![KMZ Studio – Your maps. Your routes. Your rules.](docs/brand/banner.webp)](https://kangoordev.github.io/kmz-studio/)

**English** · [Polski](README.pl.md)　|　[Website](https://kangoordev.github.io/kmz-studio/) · [Try the interactive loop](https://kangoordev.github.io/kmz-studio/#demo) · [Releases](https://github.com/KangoorDev/kmz-studio/releases)

# KMZ Studio

**A free, open-source KMZ, KML and GPX route editor for Windows.** Pick two points to cut out a section, sort a mixed layer by color, and preview the entire ride before exporting a continuous GPX track.

## Download v148 for Windows x64

| Build | Which one should I choose? |
| --- | --- |
| **[Download Setup](https://github.com/KangoorDev/kmz-studio/releases/download/v148/KMZ-Studio-v148-Setup.exe)** | For regular use. Adds a Start menu shortcut, an optional desktop shortcut, an **Open with** entry for KMZ files and an uninstaller. Keeps your current default map app. |
| **[Download Portable](https://github.com/KangoorDev/kmz-studio/releases/download/v148/KMZ-Studio-v148-Portable.exe)** | To try the app without installing it. Run the EXE directly. Settings and caches are saved in your Windows user profile. |

Both builds include Python. The interface starts in English. To switch to Polish, choose **Settings → Windows and Street View**, save your language choice and restart the app.

Both builds are unsigned. Compare the output of `Get-FileHash .\KMZ-Studio-v148-Setup.exe` in PowerShell with [SHA256SUMS.txt in the v148 release](https://github.com/KangoorDev/kmz-studio/releases/tag/v148). Substitute the Portable filename if needed.

![KMZ Studio v148 showing a sample loop, map layers and a table of route sections](docs/editor.png)

## GPX or KMZ?

- **Export GPX** to turn separate lines into one continuous track for skating, cycling or walking. Preview the direction and order of each section before saving.
- **Export KMZ** to keep line colors, layers and points in the full map. Reopen it in KMZ Studio or import it into [Google My Maps](https://support.google.com/mymaps/answer/3024836?hl=en). Check the map after import, as some styles may look different.

## Try a loop in a minute

What if the only way to reach a loop is also the way home? Draw that road once on your map and ride it twice in your GPX track. [Watch the interactive example](https://kangoordev.github.io/kmz-studio/#demo) or try it in the editor.

1. Download the [sample KMZ](https://raw.githubusercontent.com/KangoorDev/kmz-studio/main/Examples/Example.kmz) and open it in KMZ Studio.
2. Choose **Export GPX → Prepare continuous GPX route**. Use the whole map and select **Loop**.
3. Click **Simulate ride**. Watch the marker travel along the orange section in both directions.
4. Review any red sections before saving. Download the [example GPX](https://raw.githubusercontent.com/KangoorDev/kmz-studio/main/Examples/Example.gpx) to compare tracks.

![Ride preview showing the direction of travel and a shared approach used twice](docs/ride.png)

## Editing a map

Click a line to highlight it. **Ctrl + click** adds lines to a selection. You can also drag a selection area on the map or check rows in the table. Use **Ctrl+C** and **Ctrl+V** to copy between tabs.

### Split a line or extract a section

Right-click a line at the cut and choose **Split here**. To isolate a stretch in the middle, choose **Extract section** and click the second boundary on the same line. The orange preview shows which part you picked. Use two boundaries on a closed loop.

**Join** turns touching sections into one line. **Group** keeps separate sections together without drawing connections between them.

### Sort a mixed layer by color

1. Set the layer and search filters to narrow down the list.
2. Choose **Select by color** below the table. Pick one or more colors to check the matching lines. This replaces any previous checks.
3. Choose a destination under **Lines → Layer**. Clear **Use layer color** to keep the original colors, then click **Move to layer**.

![Selecting several line colors and viewing match counts](docs/select-by-color.png)

### Routing and custom rules

- Draw manually, follow roads by bike or on foot, or route along lines in a KMZ. Drag points to adjust the route.
- Match a GPX track to a reference KMZ, review unmatched sections, add kilometer markers or generate a random loop.
- Start with the empty **Neutral** profile. Set up layers and routing priorities under **Settings → Profiles and layers**. Saving a profile and applying it to a map are separate actions.
- In **Suggestions and actions**, assign an action to a suggested name. For example, switch a line to dashed while keeping its style. You can set color, width and destination layer to **Unchanged** independently.

## Optional Chrome extension

Drag **View in Street View** to a location on the map. The optional extension manages Chrome window placement and the split between the panorama and the map.

1. Launch KMZ Studio once. Open **Settings → Windows and Street View** and locate the extension folder.
2. In Chrome, open `chrome://extensions` and turn on **Developer mode**.
3. Choose **Load unpacked** and select that folder. On a new installation it is `%LOCALAPPDATA%\KMZ Studio\Street View`.
4. KMZ Studio updates the files at startup. After an update, click **Reload** on the extension card in Chrome.

## Data and development

Map editing is local. Basemaps, place search, road routing, online elevation and Street View use external services. GraphHopper is optional and requires your own API key. [Review services and local data](SERVICES.md).

[Build and test on Windows](installer/BUILD.md) · [Report an issue](https://github.com/KangoorDev/kmz-studio/issues) · [Logo and banner](docs/brand/)

Please share a small example when reporting issues. Remove personal coordinates, map paths and credentials before sharing files.

## License

The [MIT License](LICENSE) lets you use, modify and redistribute KMZ Studio and its Chrome extension, including commercially. Keep the copyright and permission notices in all copies or substantial portions of the software.

Third-party components retain their [own licenses](licenses/). Map data and online services are subject to their providers’ terms.
