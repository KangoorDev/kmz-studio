# Data and connected services

KMZ Studio edits files on your computer. Portable and Setup use the same local settings. Both editions can contact external services. Requests can reveal your IP address, approximate area, search terms or precise route coordinates.

## Local files

- `%LOCALAPPDATA%\KMZStudio` holds preferences, profiles, map paths, recent searches, custom colors and the local tile and elevation caches. Keep this folder private.
- On launch the editor prepares the optional Chrome extension in `%LOCALAPPDATA%\KMZ Studio\Street View`. Earlier installations can retain a previous location. The settings dialog shows the active folder. Chrome activation is manual. After the files change, reload the extension in Chrome.
- Setup keeps user maps, profiles and the Chrome add-on when you uninstall. Remove the extension in Chrome if you no longer want it.
- KMZ archives can contain descriptions, attachments, original geometry and editing metadata in `kmz-editor-state.json`. Check the archive before sharing. A GPX can disclose your route, names and elevations. Exported profiles include custom names and rules.

## Network features

| Feature | Recipient and request |
| --- | --- |
| Basemap | [OpenStreetMap](https://www.openstreetmap.org/copyright) or [CyclOSM](https://www.cyclosm.org/) receives tile positions and zoom levels. Map data © OpenStreetMap contributors. Turn off the basemap to stop new tile requests. |
| Road routing | [OSRM / FOSSGIS](https://routing.openstreetmap.de/about.html) or [GraphHopper](https://www.graphhopper.com/) receives route endpoints and the walking or cycling profile. Automatic mode can retry through OSRM. [Report an OSM map issue](https://www.openstreetmap.org/fixthemap). |
| Place search | [Photon](https://github.com/komoot/photon) receives the search text and language preference. |
| Elevation | [Open Topo Data](https://www.opentopodata.org/datasets/eudem/) receives sample coordinates. EU-DEM / Copernicus data is funded by the European Union. Elevations are estimates and coverage is regional. |
| Street View | The browser opens [Google Maps](https://www.google.com/help/terms_maps/) with a point and viewing options. The optional extension adjusts the layout on matching Maps pages. It uses display information and browser storage for window positioning. Changes to Google's interface can affect the layout. |
| External icons | A map can reference images hosted by a server chosen by the author. |

Public endpoints may limit requests. Avoid bulk downloads. See the [tile usage policy](https://operations.osmfoundation.org/policies/tiles/). Alternate endpoints can be configured with `KMZ_TILE_URL`, `KMZ_PHOTON_URL` and `KMZ_ELEVATION_URL`. Keep attribution appropriate to the provider.

## GraphHopper

Supply your own key in Settings → Services if needed. The editor uses Windows Credential Manager under `KMZ Studio/GraphHopper`. The `GRAPHHOPPER_API_KEY` environment variable takes precedence at startup. Do not include your key, full routing URLs or private maps in issue reports. If a key is disclosed, revoke it in the [GraphHopper dashboard](https://graphhopper.com/dashboard/).
