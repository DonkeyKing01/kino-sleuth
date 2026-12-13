# Explore a scene or a neighbourhood

The commands below run from the skill folder. Quote paths and replace example files with the
current case. Each check-in uses its own pose, gate, film and output directory.

## Beyond the frame

When delivering the card, pass `--explore-out explore.json` to `card.py`. Read the returned actions
after the card is complete. Use the invitation once, as described in [SKILL.md](../SKILL.md).
A bare “yes” picks the first action. For “both”, render the panorama first, then look nearby.

```bash
uv run scripts/around.py --pose align.json --setgate setgate.json --lang zh --out around.json --sheet around.jpg
```

- Reuse the visually checked, north-calibrated street panorama. Check the gate for the **same**
  scene and public access. A site pin or 3D camera solve alone supports only nearby discovery.
- Without `--sheet`, all five directions are computed offline. The card manifest includes these
  values already. For a single Google Street View link, read `panorama.views` by `id`, e.g. `behind`.
  Include the capture month and the expiry caveat from `link_note` with shared Google links.
  Baidu uses the local projection. A request to see the views calls for the sheet.
- Inspect the rendered sheet. Give one concrete observation, the provider, the capture date (or
  “date unknown”), and the image. The gold frame shows approximate framing within the wider view.
  This is the scene at street-view capture time. Treat objects outside the frame as observations
  about that capture only. Keep provider imagery and movie stills local.
- For `skipped`, honour `reason`. For `sheet_error`, keep the directions and any working links. Display
  only the sheet named by the current JSON. [Google Maps](https://developers.google.com/maps/documentation/urls/get-started#street-view-action)
  limits the linked field of view to 100° and can use a nearby capture when a panorama ID expires.

## Nearby

1. Start from the user's public map pin or a verified public check-in. Resolve a place name with
   `site.py resolve`, checking the city and actual returned place. Ask a single clarifying question only
   when location is missing or materially ambiguous. Use a public landmark near a private address.
2. Preserve filters and use 1.5 km by default. The examples show alternative entry points. When
   asked for **other** movies omit the starting film with `--exclude-film QID`. For other scenes of
   the same title, keep it and skip the starting scene when writing the answer.
3. List up to five useful stops with film, year, place, straight-line distance, evidence link and
   precision (site or camera). Group the same place across films. Separately label any worthwhile
   Wikidata leads. If the user asked for a walk, include the stops in order, estimated duration,
   the SVG and the walking links, even when online search failed. State the limits of the data.

```bash
uv run scripts/site.py resolve "中環站" --country hk --budget 20 --json-out origin.json
uv run scripts/nearby.py search --at 22.2816,114.159 --radius 1.5 --director "Wong Kar-wai" --minutes 60 --start 2026-12-13T15:00+08:00 --map walk.svg --out nearby.json
uv run scripts/nearby.py search --pose align.json --setgate setgate.json --exclude-film Q19806501 --radius 3 --out others.json
```

`--actor`, `--director`, `--year-from` and `--year-to` combine. Use inclusive release years for decades.
People filters match names in film credits. They do not establish that a performer appeared at a
particular stop. Try the alternate-language name when labels are sparse. `--lang zh` requests a
Chinese SVG and available local labels. Output `verified` contains sourced, publicly accessible
locations from the small [starter sample](../data/public-scenes.json) and any specified local library.
Each site marker represents a street or venue, with no claim of an exact camera position.

### Verify before adding stops

`candidates` are [Wikidata filming records](https://www.wikidata.org/wiki/Property:P915), with
a query cap of 500 nearby film/place pairs. Coordinates can describe whole cities. Omit sensitive
locations. **Never route to a raw lead.** `wikidata_status` distinguishes `ok`, `empty`, `unavailable`
and `offline`. An outage or sparse data says nothing about whether a shoot occurred.

If the catalogue is sparse, check local-language film commission, production or tourism sources,
including for films missing from the search. Verify an identifiable public scene and a public stop.
Use `film.py id`, `site.py resolve` and `site.py pin` with a named source and defensible radius, or solve
a still as usual. Run `setgate.py` for that location with evidence for both the scene and access.
Use a temporary trip folder to collect verified stops, then rerun the search with `--library trip`.
Give research leads only when none can be verified, or suggest a longer radius when appropriate.
Never convert a narrative location, an address match or P915 alone into a stop.

```bash
uv run scripts/nearby.py save --film film.json --pose site.json --setgate setgate.json --place "Public venue" --source "<scene-specific source URL>" --library trip
uv run scripts/nearby.py search --at 22.2816,114.159 --library trip --offline --minutes 60 --lang zh --map walk.svg --out walk.json
```

For a personal collection, use the user's chosen folder. `save` keeps small `*.kino.json` records
without stills, names of visitors or a history of searches. Re-saving the same film and viewpoint
updates the record. Keep personal files local. Only load trusted, reviewed libraries.
Use `--offline` to keep the search origin local. Online search sends the supplied centre and radius
to Wikidata. Opening a navigation link shares its waypoints with the map provider.

### Timing and map

Supply `--minutes` for a one-way itinerary. If the user asks for a walk without specifying a
duration, use a stated 60-minute budget. Default dwell time is ten minutes per stop, adjustable
with `--dwell`. The estimate includes the first leg from the origin, rounds each straight-line leg
up at 75 m/min and excludes the return. When a map is available, open the walking links and use the displayed walking time plus dwell
for the user-facing estimate. Label the SVG as a straight-line preview. If the mapped trip exceeds
the budget, shorten the walk and check again. Check access, opening hours and detours. When the budget fits no stops, give the nearest
verified place and explain the constraint. Use the current JSON's `map` field to identify a new SVG.

For a timed walk, pass the destination's local date and time with UTC offset in `--start`. Use
`--sun-rel` on **save** only with observed lighting from a camera-level still. A daylight match
within 10° of the target solar bearing can earn a detour of up to two walking minutes. Solar position
is an estimate. Terrain, cloud, local shadows and closures still need checking. With no target light,
the itinerary follows the nearest feasible stop.
