---
name: kino-sleuth
description: Find where a movie still was shot, solve the camera pose or confirmed site, check for sets and VFX, compare then and now, and make a check-in card. Explore behind the camera with five views from the same panorama. Also works starting with a landmark, map pin or public check-in to find nearby filming locations or plan a walk by director, actor, decade or time available. Use for movie still geolocation, what is behind the camera, nearby film locations, 电影取景地, 机位, 打卡, 镜头之外, 摄影机背后, 反向圣地巡礼, 我附近拍过什么电影, 导演路线 and 电影散步。
---

# kino-sleuth

Give a fan a **check-in card** from a still or a **film walk** from a place. Explain the evidence, the precision of each location and what visitors can see from a public spot.

Every claim points at a command that ran and a file it produced. The film's own account of itself is a lead; the frame and today's geometry have to agree with it.

> `${CLAUDE_SKILL_DIR}` means the directory containing this `SKILL.md`. Claude Code substitutes it automatically; in Codex, Cursor, Gemini CLI, OpenCode, DeepSeek Harness, MiniMax Code, or Windows PowerShell, **replace `${CLAUDE_SKILL_DIR}` directly with the quoted path to this folder** (leaving it unset expands to `/scripts/...` and fails). Always wrap paths containing spaces or non-ASCII characters in double quotes.

## Start with the user's intent

- **Still → card.** Follow steps 1–8 and deliver the result first. Include `--explore-out explore.json`
  in step 8. The small manifest is computed offline. Keep the case files together for replies.
- **Place → nearby films.** A public landmark, neighbourhood or pin works on its own. Go straight to
  [Nearby](references/explore.md#nearby). For “near me” without a usable location, ask once for a
  nearby landmark or pin. Respect an explicit radius, director, actor, decade, departure time or budget.
  Give verified stops and separate research leads. Plan a walk immediately when requested.
- **Follow-up.** Use only the current scene’s successful check-in and its own access verdict. Never carry an invitation over from a previous scene. “Turn around / 看看背后” uses
  [Beyond the frame](references/explore.md#beyond-the-frame). “What else was shot here? / 附近呢”
  uses Nearby. If the user already named an action, do it directly. Keep the answers in their language.

## Layers

| Layer | Who | Tools |
|---|---|---|
| Film facts: title, year, director, where the production says it shot | **Script** | `film.py` |
| Frame reading: format, colour, subtitles, watermarks, what is in the picture | **Script measures, you read** | `still.py` |
| Place: which city, which street, which building | **Vendored geo-sleuth** (scripts rank, you judge) | `vendor/geo-sleuth/scripts/*` |
| Camera pose / confirmed site (3-tier ladder) | **Script searches, you confirm** | `reframe.py`, `vendor/.../pose.py`, `site.py` |
| Real place or set? | **Script weighs, you decide** | `setgate.py` |
| Then and now | **Script** | `thennow.py` |
| Card, light, route | **Script** | `card.py` `lightmatch.py` `route.py` |
| Look around or find nearby sites | **Script, you verify** | `around.py` `nearby.py` |

## Hard rules

1. **No coordinate without a command.** A position, a heading, or a radius appears in the answer only if a script in this session produced it (`reframe.py`, `pose.py`, or `site.py` backed by `resolve` / `osm.py` / `poi.py` / Wikidata). Always state the precision tier (`camera-level` vs `site-level`). For place-first discovery use `site.py resolve` or a supplied public pin and cite the sources returned by `nearby.py` for verified stops.
2. **A still is not a photograph of a place.** Sets, backlots, matte paintings, rear projection and digital extensions are normal in film. Run the gate (step 6) before promising a visit; a set can be interesting to visit, but the card has to say it is a set.
3. **The film's account is a lead.** "Filmed in Bangkok" does not make a Bangkok street the place in the frame. The frame's own geometry decides.
4. **"Now" is a capture date, not today.** Every street-view image or reference photo carries its capture date; put it next to the claim. The "then" image is the capture closest to the filming year, and the gap in years is printed.
5. **The solved position is the street-view car's position.** The film camera stood within a few metres of it unless the frame shows otherwise; `position_spread_m` is the lower bound on how well the position is pinned.
6. **Inliers rank, they do not prove.** Open the sheet and compare at least three invariant features (building outline, window rhythm, kerb line, ridge, pole positions) before stating a pose. A high count on a repetitive scene (arcades, escalators, brick) is not a match.
7. **The still belongs to its owners.** Keep it on this machine, show it small, credit it. Reverse image search uploads it to the search engines the user is using; say so once. Never publish a still.
8. **No trespass, no private homes.** If the spot is private, a residence, a working site or a closed set, the card stops at the nearest public point and says so. Do not direct anyone into a private garden to recreate a frame.
9. **A failed service blocks that route, not the investigation.** One search engine, one API or one street-view provider being down is normal. Use the next route, say which one you used, and never silently drop a step because it failed once.

## Still workflow

Steps 1–3 are cheap and often enough to name the film and the city. Do not skip step 6.
`references/worked-example.md` walks real stills through every step with commands and outputs.

### 1. Clean the still and read the frame

```bash
uv run ${CLAUDE_SKILL_DIR}/scripts/still.py clean still.jpg --out-dir still/ [--mask x0,y0,x1,y1 ...] [--sub-band y0,y1 | --no-sub]
```

`still/frame.jpg` is the frame without bars (subtitles kept, for reverse search and for the card),
`still/frame_match.jpg` has the subtitle band and masks painted flat, `still/frame_nosub.jpg` has the band
cropped away, `still/frame_grid.jpg` carries a clean round-interval pixel grid for reading off positions,
and `still/still.json` holds the measurements and `skip_boxes_frac`. The subtitle band is a proposal:
if it is wrong, pass `--sub-band y0,y1`, `--mask`, or `--no-sub` to turn it off.

Read the frame yourself and write down what is in it: buildings, street furniture, signs, vegetation, light
direction, and anything that could be a set (see `references/set-vs-location.md`).

### 2. Identify the film — several routes, in this order

```bash
uv run ${CLAUDE_SKILL_DIR}/vendor/geo-sleuth/scripts/intake.py still/frame.jpg --out-dir intake/
uv run ${CLAUDE_SKILL_DIR}/scripts/film.py id --title "<title>" [--title "<original title>"] [--year YYYY] --out film.json
```

- **Reverse image search** (`intake.py`, Baidu + Yandex through a local browser): a film still is usually
  indexed, so the title and often the scene fall out of it. If one engine refuses, the report says so and
  the other still runs.
- **Subtitles and signage**: `intake.md` lists the OCR text; a distinctive subtitle line identifies the
  film and the scene when the image search does not.
- **Keyword image search** (`vendor/geo-sleuth/scripts/revimg.py --query "<film> 剧照"`): useful when the
  film is known and the scene is not.
- **Your own web search**, in the film's language, for the scene, the actors and the location.
- **`film.py`** turns a title into facts: in one batch request per edition it looks up the title plus
  disambiguated variants (`Title (film)`, `Title (电影)`, `Title (YYYY film)`), validates Wikidata
  `is_film_type`, extracts director/colour/aspect ratio/IMDb/Douban/filming & story locations, and
  pulls filming sentences verbatim. When the winning language edition has fewer than three filming
  sentences, it automatically enriches from the companion `enwiki`/`zhwiki` sitelink. Replies are cached
  for a week under `.kino-cache/wikipedia/`.

### 3. Name the candidate place

Use the vendored geo-sleuth core scripts and `vendor/geo-sleuth/references/` (`board.py`, `poi.py`, `osm.py`,
`tiles.py`, `sat_scan.py`, `match.py`): put every candidate on the board, rank by evidence, and do not
hand-pick. Film facts give the first candidates (a named street, a hotel, a bridge, a studio). A still that
shows a real skyline, a real street and a real sign is a location candidate; a still that shows a painted
sky and no street furniture is a set candidate. Reserve nearby discovery for an explicit request. Wikidata P915 yields leads, sometimes a whole city.

### 4. Solve the camera pose

```bash
uv run ${CLAUDE_SKILL_DIR}/scripts/reframe.py align still/frame.jpg --at <lat,lon> --radius 60 \
    --film-year YYYY --still-json still/still.json --out align.json
```

Both **Google Street View** and **Baidu Panoramas** (mainland China) are fetched once per panorama as
equirectangular tile images, trimmed of legacy black padding, calibrated to true north (and horizon pitch
on Baidu), and re-projected locally. Coarse search projects overlapping wide-angle tangent views, matches
with RootSIFT + RANSAC (with orientation and aspect-ratio sanity checks), recovers closed-form
`(heading, pitch, hfov)` proposals directly from each valid homography, and runs local refinement +
1° polish. When `--film-year YYYY` is passed and latest panoramas score below 20 inliers, the solver also
checks historical captures closest to the filming year.

- `--engine auto` (default) uses Baidu panoramas inside mainland China and Google everywhere else;
  `--engine gsv|baidu` forces one. Always state which engine and which capture date the pose rests on.
- `--matcher auto` (default) runs fast RootSIFT first and lazily invokes `_dino.py` (`facebook/dinov2-small`
  global + dense-patch RANSAC) only when RootSIFT falls below 15 inliers (decades of grain, dusk/night,
  snow, murals, CGI sky); `--matcher sift` keeps it purely lightweight.
- `--focus x0,y0,x1,y1` restricts matching to real architectural boxes inside the full frame (useful below a
  CGI sky or around large foreground actors) without shifting the optical centre; `--skip` excludes boxes.
- `--heading 120 --spread 40` narrows the arc; `--fov 20,35,50` guides the telephoto fallback; Baidu skips
  underground tunnels (`隧道`) by default unless `--include-tunnels` is passed.
- **Tier 2 — When street view does not cover the camera** (rooftops, steps, parks, waterfronts, overlooks with visible skyline or landmarks): use the vendored `geo-sleuth` geometric solvers (`board.py`, `pose.py solve` with ≥4 3D control points, or `terrain.py fit` for mountain skylines). `setgate.py`, `lightmatch.py`, `card.py`, and `route.py` accept `pose.py`'s solved JSON directly alongside `align.json` and label its provenance and 95% error radius.
- **Tier 3 — Confirmed Filming Site (MANDATORY fallback when Tier 1 & Tier 2 cannot pixel-lock a confirmed real location):**
  Always attempt Tier 1 (and Tier 2 when distant skyline/landmarks exist) first — never jump straight to Tier 3 on a solvable street scene. When a confirmed real filming venue still cannot lock pixel geometry (e.g., renovated or demolished scenery such as a 1989 wooden station fence replaced before 2003, off-road railway platforms/parks/interiors with no street view, or a tight character portrait against ocean/foliage), **never deliver an empty "coordinates withheld" card**. Complete Tier 3 instead:
  ```bash
  uv run ${CLAUDE_SKILL_DIR}/scripts/site.py resolve "<venue name>" [--country tw|hk|jp|us|cn] --out cands.json
  # Verify the exact sub-site (platform, courtyard, shoreline) on satellite imagery via vendor/geo-sleuth/scripts/tiles.py
  uv run ${CLAUDE_SKILL_DIR}/scripts/site.py pin --at <lat,lon> --name "<venue>" --address "<address>" \
      --radius 60 [--look-toward <coast_or_landmark_lat,lon>] \
      --source "<provenance>" --reason "<why pixel lock failed>" --out site.json
  ```
  Then search for a modern reference photo of the venue (`thennow.py --now-photo` or `card.py --now-photo`), compute daylight/golden-hour windows with `lightmatch.py --pose site.json`, and pass `--site site.json` to `card.py`. The card delivers the confirmed satellite pin, venue radius ring, daylight bar, and scannable map QR code while transparently labelling precision as `Medium (Site)` / `中（场址）`.
- Outputs (Tier 1): `align.json`, `align.jpg` (still, best view, 50/50 blend, and top distinct panoramas), and
  `align_best_view.jpg`.

### 5. Confirm with your own eyes

Open `align.jpg`. Compare invariant features, not vehicles, signs or foliage. If the top pose is wrong,
look at the next ones; if all are wrong, the place is wrong or the frame is a set.

### 6. The gate: real place, set, or effects

```bash
uv run ${CLAUDE_SKILL_DIR}/scripts/setgate.py --film film.json --align align.json \
    --cue "what you see in the frame" --cue-side location|set|vfx --cue-weight 1|2|3 \
    [--geometry-contradicts] --access public|private|restricted|unknown --out setgate.json
```

The script weighs the film's account, your frame cues and today's geometry (using `nearest_pano_dist_m`
to separate missing street-view coverage `uncovered` from `unmatched` and explicit visual contradiction
`--geometry-contradicts`), and writes a verdict plus `visitable_status` (`yes | restricted | unknown | no`).
A verdict of `studio-set` or `vfx` ends the search for a coordinate; the card then names what a visitor
can actually see.

### 7. Then and now

**Street-view mode** (when a pose solved with ≥ 15 inliers):

```bash
uv run ${CLAUDE_SKILL_DIR}/scripts/thennow.py still/frame.jpg --pose align.json --film-year YYYY --out thennow.json
```

**Reference-photo mode** (for pedestrian steps, gardens, courtyards, or sites without street-view coverage):

```bash
uv run ${CLAUDE_SKILL_DIR}/scripts/thennow.py still/frame.jpg --now-photo today.jpg \
    --still-json still/still.json --now-date YYYY-MM --now-source "<credit>" --film-year YYYY --out thennow.json
```

Writes `thennow.png` (still | then | now, blends, change map), `now_view.jpg`, and when available
`then_view.jpg` and `change_map.jpg`. Legacy street-view captures (such as 2008–2009 Google Street View)
are automatically stepped down to their valid zoom and trimmed of tile padding before alignment. When
two captures cannot be geometrically aligned (< 15 inliers), the change heatmap is withheld honestly rather
than drawn over unaligned frames. Read `references/then-now.md` for what to write in the change ledger.

### 8. Light, card, route

```bash
uv run ${CLAUDE_SKILL_DIR}/scripts/lightmatch.py --pose align.json|pose.json|site.json [--sun-rel <deg>] [--elev 20:50] [--tz <IANA tz>] --out light.json
uv run ${CLAUDE_SKILL_DIR}/scripts/card.py --film film.json --still still/still.json [--pose align.json] [--site site.json] \
    [--thennow thennow.json] [--now-photo today.jpg] --light light.json --setgate setgate.json --notes notes.md --scene "<scene>" --explore-out explore.json --out card.png
uv run ${CLAUDE_SKILL_DIR}/scripts/route.py --poses a.align.json b.site.json --out route.json --map route.jpg
```

`notes.md` is yours: what changed since the filming, how to get there, where to stand, what is private or
unsafe, and what a visitor will actually see. `card.py` supports `--lang auto|en|zh`, accepts all three
precision tiers (`reframe.py` `align.json`, `vendor/geo-sleuth/scripts/pose.py` solved JSON, or `site.py`
`site.json` via `--site`/`--pose`), grows dynamically (never clips), shows a 3-panel strip (`still | then | now`)
when `then_view.jpg` aligns or a 2-panel comparison with `--now-photo`, falls back to Esri World Imagery when
Google satellite tiles throttle, renders a compass/FOV dial (or site-precision radar), 24h daylight bar,
confidence pills and scannable map QR code (dual Amap + Google Maps inside mainland China; Google Maps outside
China). Supply the gate for this same case. Navigation and discovery require verified public access.
For a restricted place explain access and use a separately checked public viewpoint for any directions.

## After delivering the card

Read this run’s `explore.json` only after `card.py` succeeds. After delivering the card, comparison and
relevant evidence, ask **one** brief, scene-specific question. Recommend the first available action. “Yes / 好 / 按推荐” selects it. “Nearby / 附近” selects the walk search. “Both / 都要” runs the available actions in order. Do not repeat the invitation after a reply, a
decline, a request for the card alone, or an explicit exploration request. Do not prefetch extra
imagery or query nearby films just to ask.

- `["around", "nearby"]` — “想原地转 180°，看看极乐寺站对面吗？也可以说「附近」找其他取景地。”
  Match the landmark to this scene. Use `panorama.pano_id` and `panorama.date` from the manifest.
- `["nearby"]` — “想看看这座桥附近还拍过哪些电影吗？” A public site or resection can start a search.
- `[]` — finish with the main result. Withhold these actions for sets, VFX, weak guesses, disputed
  geometry, private or restricted locations, and uncertain access.

Follow [the exploration guide](references/explore.md) for commands, verification and output.

## Still output

1. One sentence: film, scene, place, camera position and heading — or "this frame is a set / cannot be placed".
2. Coordinates (WGS84) with the position spread, heading, pitch, field of view and 35 mm equivalent focal length.
3. The card image and the then/now sheet.
4. The reasoning chain: clue → inference → commands run and files produced.
5. Tiered confidence (table below), each level rated separately.
6. What is excluded and why, and what is still open.
7. When nothing can be placed: the level that is settled, the routes tried, and the one thing that would move it.

| Level | High | Medium | Low |
|---|---|---|---|
| Film | Title confirmed by reverse search and by the article; year matches | Title from one source, year plausible | A guess |
| Place (city / area) | Two independent constraints agree | The film's account plus one frame clue | The film's account alone |
| Position | Camera-level: ≥30 inliers, best/median ≥10, spread ≤15 m, and 3 features confirmed by eye (or 3D RMS ≤8 px, radius ≤25 m) | Camera-level 15–29 inliers / DINOv2 / 3D verified; or **Site-level** confirmed real venue (`site.py`) with satellite check | Unverified guess or unlocated |
| Angle | Camera-level position high, zoom 0.9–1.1, roll <5° | Camera-level medium; or geographic approximate bearing (`--look-toward`) | On-site adjustment needed or unconfirmed |
| Then/now | Both captures show the still's view (≥15 inliers) | One capture does | Neither does |
| Visitable | Public spot, gate says location | Restricted access, or hybrid | Set, effects, or private |

## Budget and stopping

- Reverse search counts as one call. If three different routes find nothing, go back to reading the frame.
- Search the pose with the machine: look at the top rows and `align.jpg`, not at every candidate.
- A place that fails twice is a reason to change the candidate, not to keep scanning the same spot.
- Stop searching for a camera pose when the gate says `studio-set` or `vfx`, or when no remaining action would separate candidates. When the real filming venue IS confirmed yet the frame has no lockable street-view/skyline geometry (renovated scenery, railway platform, interior of a real landmark, close-up against sea/trees), **do not stop at an empty withheld card** — complete Tier 3 (`site.py` + `lightmatch.py` + modern reference photo if available + `card.py --site`) so the fan receives actionable venue coordinates, satellite map, golden hour, and QR navigation.

## Runtime

- Python 3.10+, `uv`, `curl`. Always `uv run ${CLAUDE_SKILL_DIR}/scripts/xxx.py`; each script declares its dependencies.
- First setup: `uv run ${CLAUDE_SKILL_DIR}/scripts/doctor.py --network` (checks local tools, vendored `geo-sleuth`, browser, Wikipedia, Wikidata, GSV, Baidu, Esri & DINOv2 cache).
- Offline self-test: `uv run ${CLAUDE_SKILL_DIR}/tests/test_kino_sleuth.py`.
- Reverse search uses local Chrome (Playwright Chromium as fallback). OCR prefers Apple Vision on macOS.
- Caches go to `.kino-cache/` in the working directory; `vendor/geo-sleuth` uses `.geo-cache/`.
- No API key, no account, no paid service is required by any script in this skill.

## Files

| Path | What |
|---|---|
| `scripts/doctor.py` | local & network diagnostics for kino-sleuth and vendored geo-sleuth |
| `scripts/still.py` | frame clean-up and readings |
| `scripts/film.py` | film identification, cross-language production facts, films-shot-here |
| `scripts/reframe.py` | camera pose by local panorama tile alignment (Google or Baidu) |
| `scripts/_dino.py` | lazy-loaded DINOv2 semantic + dense-patch fallback matcher |
| `scripts/site.py` | Tier-3 confirmed filming-site geocoder (`resolve`) and pinner (`pin`) |
| `scripts/setgate.py` | real place vs set vs effects |
| `scripts/thennow.py` | then/now at the solved pose or against a reference photo |
| `scripts/lightmatch.py` | dates and times that reproduce the light |
| `scripts/card.py` | the check-in card |
| `scripts/route.py` | itinerary over several verified stills |
| `scripts/around.py` | five bearings and an optional local sheet from a matched panorama |
| `scripts/nearby.py`, `scripts/_walk.py` | public scene search, local collection, time-budgeted walk and SVG |
| `data/public-scenes.json` | a small, sourced public starter catalogue |
| `references/*.md` | method notes, including a worked example |
| `tests/test_kino_sleuth.py` | offline unit tests covering all core modules |
| `vendor/geo-sleuth/` | the upstream photo-geolocation skill, unmodified (MIT) |
| `tools/random_stills.py` | validation harness: seeded random stills |
| `tools/run_case.sh` | steps 4–8 in one command for a prepared case directory |
