# Validation

Five seeded stills, a complete worked case, and [follow-up and place-first checks](#explore-checks) with reproducible commands.

## Part 1 — five random stills (seed 20261206)

`tools/random_stills.py --seed 20261206 --n 5` drew five films from a pool of 30 classics and one
landscape frame per film from a keyword image search, the way a fan would hand one over. The draw, the
queries and the source page of every still are in `validation/stills/stills.json`. Ground truth comes from
sources the skill does not consult, quoted with URLs below.

Two first draws were not usable frames and were re-drawn; the rejections are recorded in `stills.json`:

| Film | First draw | Why it was rejected | Accepted still |
|---|---|---|---|
| Psycho | title card | no place in the frame | the house on the hill |
| Midnight in Paris | close-up of a face | no place in the frame | the lily pond |

| # | Film (year) | Still | Film layer | Pose search | Gate | Card | Ground truth | Verdict |
|---|---|---|---|---|---|---|---|---|
| 1 | The Dark Knight (2008) | interrogation room | title confirmed (zh.wikipedia 黑暗騎士, 2008) | not run: interior | **studio-set** | no coordinate | interiors on stages; exteriors in Chicago, London, Hong Kong | correct |
| 2 | Suzhou River (2000) | lane door | title confirmed (IMDb tt0234837, Douban 1299661) | no Google panorama within 100 m (mainland China) | **unknown** | no coordinate | shot along Suzhou Creek; the lane is not documented | honest |
| 3 | Psycho (1960) | the house on the hill | title from reverse search; facts rate-limited | no panorama within 250 m of the backlot | **studio-set** | no coordinate | built on the Universal backlot in 1959, still standing | correct |
| 4 | Midnight in Paris (2011) | lily pond | title from reverse search; facts rate-limited | 12 panoramas, best **8 inliers** | **location** | no coordinate (below the floor) | Monet's garden at Giverny | correct |
| 5 | North by Northwest (1959) | stone wall and door | title from reverse search; facts rate-limited | 12 panoramas, below the floor | **studio-set** | no coordinate | MGM stage set with matte-painted exteriors | correct |

Ground-truth sources: [The Dark Knight locations](https://ventureapp.world/film-locations/the-dark-knight),
[Suzhou River](https://www.peopleapp.com/rmharticle/30018435200),
[Psycho](https://makeitweirdhorror.com/psycho-1960-filming-locations),
[Midnight in Paris](https://viebly.com/page/347/?cat=-1),
[Vandamm House](https://www.edgepedia.org/vandamm-house).

What the run shows: the pipeline does not invent positions (four of five frames cannot be placed and
every card says so), the gate separates sets from places, and film identification works from the stills
alone — reverse search named all five films and OCR read the subtitles and channel watermarks.

## Part 2 — the worked case: Roman Holiday, the Spanish Steps

Full walkthrough with every command and its output: `references/worked-example.md`.
Artifacts: `validation/demo/case/` (card, align sheets, gate, light).

| Step | Result |
|---|---|
| `still.py` | 1.333 → Academy 1.37 (the ratio the film was shot in); muted colour (colourised copy); grain sigma 6.2 |
| `intake.py` | 74 s; Baidu answered, Yandex refused the upload; labels name the film |
| `film.py` | Roman Holiday (1953), Q201293, black-and-white, IMDb tt0046250, Douban 1293839, 10 filming sentences; **1 request + 2 cache hits** |
| candidate | Spanish Steps, 41.9059, 12.4827 (from the frame: staircase, baroque façades, church and obelisk on top) |
| `reframe.py` | 15 panoramas, 4,050 coarse combinations, best **9 inliers** → no confident pose, with the four likely reasons printed |
| `setgate.py` | **location**; geometry reported as *uncovered* (no panorama where the camera stood), not as a contradiction |
| `thennow.py` | refused: a comparison at an untrusted pose would picture the wrong place |
| `lightmatch.py` + `card.py` | card with place, access, light and standing advice, and "未给出：最佳位姿只有 9 个内点（门槛 15）" instead of a coordinate |

Two more stills were tried for a solving case and failed the same way: the Mouth of Truth portico
(camera under the portico, panoramas in the piazza) and a Chicago street from The Dark Knight. The
pattern is consistent: film cameras stand in pedestrian areas — steps, porticos, gardens, backlots —
where street view has no coverage.

## Part 3 — a case where the pose solves: The Dark Knight, a Chicago street corner

Artifacts: `validation/demo/case3/` (card, align sheet, gate, light).

| Step | Result |
|---|---|
| `still.py` | 16:9, colour, light grain; a subtitle band at the bottom edge masked out of the matching frame |
| `film.py` | 黑暗騎士 (2008) |
| candidate | West Van Buren Street & South Franklin Street, Chicago — one of the film's documented street-corner locations |
| `reframe.py` | 12 panoramas, 2,160 coarse combinations; best **29 inliers** at heading 82°, pitch +1°, field of view 35° (57 mm equivalent), roll −14°, position 41.87684, −87.63532; position spread 30.8 m; **15 capture dates from 2009-05 to 2026-10** |
| visual check | the green "P / SELF PARK" sign, both façades and the elevated rail structure line up in the 50/50 blend |
| `setgate.py` | **location**; geometry *weak* (29 inliers against a sweep median of 8) |
| `thennow.py` | blocked in this session: the metadata endpoint throttled after the heavy search. The solve now records the captures, so a rerun needs no second lookup |
| `card.py` | coordinate, heading, pitch, lens, tilt, engine, navigation links, standing instructions and the change notes |

The pose is a medium-confidence one by the skill's own table (15–29 inliers), and the card says so.

## Solver self-tests

Two stills synthesised from the solver's own pinhole projection of a known panorama, so the true pose is
exact:

| Truth (heading / pitch / fov) | Recovered | Error |
|---|---|---|
| 200° / 0° / 50° | 201° / 0° / 50.0° | ≤ 1° |
| 95° / 6° / 70° | 97° / 6° / 70.2° | ≤ 2° |

## Defects found and fixed

First round (before the stills):

1. **Panorama north.** The street-view tile pyramid's longitude zero is the capture heading, not north,
   so views from tiles were 100° off. Every panorama is now calibrated from its metadata and rolled to
   north, with a render-based fallback that is trusted only when the peak is unambiguous.
2. **Field of view 15% too narrow.** A narrower view magnified the feature-rich middle and won on raw
   inliers. Scores are weighted by how close the framing is to 1:1 (`zoom`) and by tilt (`roll`).
3. **Repetitive scenes.** A station concourse gave a wrong pose 600+ inliers. Scores are weighted by how
   much of the frame the inliers cover (`spread`), and the card refuses any pose under 15 inliers.

Second round (from the stills and the worked case):

4. **Film facts were rate-limited away.** `film.py` now looks the titles up directly in one request per
   language for all of them, searches only for what came back empty, caches replies for a week and
   spaces its requests: the worked case needed 1 request where the first version needed 8–10.
5. **Level-only search missed subjects above the horizon.** The coarse sweep now tries pitch 0, 10 and
   20 by default, which matters for a church on a hill or a tower.
6. **A film's studio work made a real frame "hybrid".** The gate now counts film-level studio mentions
   only when the frame itself looks like a set or today's geometry contradicts the place.
7. **Missing coverage read as a contradiction.** A search that fails with no panorama near the camera is
   now reported as *uncovered*, which neither supports nor denies the place.
8. **Then/now at an untrusted pose.** `thennow.py` refuses to build a comparison under 15 inliers.
9. **Mainland China.** `reframe.py` gained a Baidu engine (`--engine auto` picks it inside China), so a
   Chinese film no longer stops at "no Google coverage".
10. **Card details.** The card names the engine and capture date, skips an unresolved director id, and
    reports the light for today's date rather than 1 January.
11. **Then/now needed a second metadata lookup.** The solve now stores the captures it saw, and
    `thennow.py` falls back to them when the endpoint throttles.
12. **A throttled tile service produced a black map.** The card drops the satellite panel when the
    canvas comes back empty instead of printing a black rectangle.

## Limits

- **Wikipedia throttling is real.** In the five-still run it answered for two of five films; the skill
  degrades to "film unconfirmed" and `--langs en` cuts the request count.
- **The gate's frame cues are the agent's.** They are recorded verbatim in `setgate.json`, so a reader
  can see what the verdict rests on.
- **Pedestrian areas are the normal home of film cameras**, and they are exactly where street view is
  thin. For those the card gives the place, the access and the standing advice without a coordinate.
- **No still in the five-still run produced a confident pose**, and the one frame that did solve
  (the Chicago street corner) is a medium-confidence pose. The then/now sheet is therefore demonstrated
  by the solver self-test and the code paths rather than by a film frame in this session.

## Third round — deep audit, bug fixes and solver/then-now overhaul (2026-12-10)

A full code audit and visual review of the generated artifacts surfaced 15 concrete defects and bottlenecks,
all fixed and verified end to end (14/14 offline unit tests in `tests/test_kino_sleuth.py` plus live runs):

13. **`thennow.py` crash and unprepared source fixed.** `main()` passed 7 arguments to 9-argument `realign()`
    and never called `capture_view()`; `pick_captures()` also duplicated the current Baidu panorama inside
    `TimeLine`. Now fixed, deduplicated, and verified end to end on both Google (2008-05 vs 2026-10) and
    Baidu (2015-12-29 vs 2020-02-21).
14. **Legacy 2008–2009 Google Street View black zoom & tile padding fixed.** Older Street View cameras
    return all-black tiles at `zoom=4` and pad `3328×1664` / `6656×3328` imagery inside power-of-two
    canvases, which broke both north calibration and rendering (producing black panels). `fetch_equirect()`
    now trims padding to the true 2:1 sphere and steps down empty zoom levels; on the May 2008 Chicago
    panorama (`240w8twzjMypFFbNHBIYUQ`), reference calibration inliers jumped from 242 to **1,646**,
    unlocking a real 2008-05 vs 2026-10 comparison for *The Dark Knight* (`validation/demo/case3/thennow.png`).
15. **Pose solver 9× faster with RootSIFT + closed-form homography recovery.** Replaced 3,285–4,050 brute-force
    coarse grid evaluations with 8 wide 90° tangent views + closed-form `(heading, pitch, hfov)` recovery from
    the homography, strict chirality/aspect validation, thread-local OpenCV tools (with `cv2.setNumThreads(1)`
    inside worker pools), and pitch-centred refinement (fixing the hardcoded `[-8..8]` pitch bug in `refine()`).
    On *The Dark Knight* (12 panoramas), runtime dropped from **222.4 s → 24.0 s** (9.3× faster) and position
    spread tightened from **30.8 m → 10.4 m**, with capture date `2026-10` populated from cached calibration
    metadata. On *Roman Holiday* (negative control), runtime dropped from **373.4 s → 82.5 s** cold while
    staying honestly below threshold (6 inliers).
16. **Baidu panoramas upgraded to local equirectangular tile projection (`qt=pdata`).** Replaced per-view
    `pr3d` HTTP requests (previously ~4,770 requests at default settings) with cached local tile stitching
    calibrated to true north via `NorthDir`/`MoveDir` and horizon tilt via `sdata["Pitch"]`. Verified on
    two Shanghai North Suzhou Creek Road ground-truth stills:
    - Truth `100° / 0° / 60°` → recovered **`100° / 0° / 60°`** (1,347 inliers, 28.7 s)
    - Truth `250° / +5° / 45°` → recovered **`251° / +4° / 45°`** (1,432 inliers, 30.8 s)
    Plus end-to-end Baidu timeline `thennow.py` (2015-12-29 vs 2020-02-21) and `route.py` (skipping unverified
    poses, rendering satellite view wedges, and emitting Amap + Google Maps links).
17. **`film.py` Chinese regex, batch disambiguation and cross-language filming enrichment.** Fixed Unicode `\b`
    failing on `2008年` and Chinese sentence splitting requiring spaces after `。`; expanded single-request
    direct lookup with `(film)` / `(电影)` suffixes; added automatic `enwiki`/`zhwiki` companion merge when
    the primary article has < 3 filming sentences; switched to a Wikimedia-compliant User-Agent. Verified on
    *The Dark Knight* (**52** filming sentences vs 0 previously), *Psycho* (resolved `Psycho (1960 film)`,
    **60** filming sentences), and *Midnight in Paris* (merged zh + en, **17** filming sentences + Giverny P915).
18. **Pedestrian / no-street-view comparison mode (`thennow.py --now-photo`), `setgate.py`, `lightmatch.py`,
    `card.py`, `route.py` and `run_case.sh` hardened.** Added `--now-photo` homography alignment for
    pedestrian spots; honest neutral panel when `change_map_reliable` is false; `nearest_pano_dist_m`
    coverage detection and `visitable_status` in `setgate.py`; `--pose` input + morning golden hour in
    `lightmatch.py`; dynamic-height non-clipping canvas, CJK/word/kinsoku wrapping, 3-panel `still | then | now`
    strip, wide-cropped satellite panel with Esri fallback, site access row, and aligned angle confidence in
    `card.py`; negative-coordinate `argparse` support across all coordinate-taking CLIs; `--no-sub` and
    round-interval grids in `still.py`.

## Fourth round — 10-still real-world stress benchmark & DINOv2 hybrid matcher (2026-12-10)

Stress-tested ten diverse real exterior stills spanning 1953–2019, four continents, Google Street View and
Baidu Panoramas, bilingual subtitles, white/letterbox margins, twilight lighting, winter snow, murals,
CGI skies, and pedestrian-only negative controls.

Before upgrading, pure RootSIFT solved only **1 of 4** street-view-covered real film scenes (failing on
1994 Monument Valley terrain at 13 inliers, 1995 Vienna bridge at 6 inliers, 2019 Bronx stairs painted with
a rainbow mural at 4 inliers, and 1953 vs 2024 Spanish Steps photo at 0 inliers), while Baidu in Chongqing
grabbed 6/6 underground tunnels beneath Luohan Temple.

Fixes shipped and verified in Round 4:

19. **Lazy DINOv2 semantic + dense-patch RANSAC fallback (`scripts/_dino.py`).** Invoked only when
    RootSIFT scores < 15 inliers (`--matcher auto`), keeping fast SIFT solves zero-overhead while
    recovering closed-form poses across decades, colour grades, murals and foreground actors under a strict
    dual gate (`glob_sim >= 0.62`, `margin >= 0.14`, `inliers >= 20`, `mean_inlier_sim >= 0.66`,
    `spread >= 0.20`, `zoom in [0.72, 1.38]`). Also aligns cross-decade `then_vs_now` pairs in
    `thennow.py` (unlocking real change maps for *The Dark Knight* 2008→2026 and *Forrest Gump* 2008→2025).
20. **40× faster historical north calibration (`_ref_offset`).** Replaced 144 serial brute-force SIFT calls
    with 8 wide tangent views + closed-form `recover_pose_from_H`.
21. **Baidu underground-tunnel filter.** `BaiduSource.panos()` skips roads named `隧道` by default
    (`--include-tunnels` overrides), fixing multi-level Chinese cities (Chongqing, Shanghai Bund).
22. **White/solid screenshot border removal (`still.py`), parallax/warp-border guards (`thennow.py`),
    tolerant Baidu JSON (`random_stills.py`), bilingual same-QID confidence & title cleanup (`card.py`),
    adaptation-clause exemption (`film.py`), and lean cross-platform PEP 723 dependencies** (zero third-party
    deps in `film.py`/`setgate.py`, `tzdata` on Windows in `lightmatch.py`, `pillow-heif` in `still.py`).

| # | Real still | Challenge | RootSIFT only | Hybrid RootSIFT + DINOv2 |
|---|---|---|---|---|
| 1 | *The Dark Knight* (2008), Chicago | 18y gap, 2008 legacy GSV | 24 s, SIFT locked, no change map | **SIFT locked + 2008→2026 DINOv2 change map (19%) + 3-panel card** |
| 2 | *Forrest Gump* (1994), Monument Valley | 31y gap, bilingual subs, white margins | 13 inl (rejected) | **White margins stripped; SOLVED (`h=232° p=+2° fov=40°`, sim 0.84 / 43p) + 2008→2025 change map (8%)** |
| 3 | *Before Sunrise* (1995), Vienna | 30y gap, 2 foreground actors | 6 inl (wrong building) | **SOLVED (`h=130° p=0°`, exact Zollamtssteg bridge + lion statue, sim 0.69 / 20p)** |
| 4 | *Joker* (2019), Bronx Stairs | +28° steep pitch, stairs painted rainbow mural | 4 inl (wrong brick wall) | **SOLVED (`h=278° p=+28° fov=89°`, Trekker stairs through mural, sim 0.70 / 36p)** |
| 5 | *Inception* (2010), Paris | Top 55% CGI folding sky | 7 inl, 204 s | **Exact Rue Bouchut ranked #1 (`h=259°`, sim 0.90 / 32p)**; conservatively unconfirmed (Paris median 0.79) |
| 6 | *Roman Holiday* (1953) `--now-photo` | 71y gap, colorized grain vs 2024 photo | 0 inl | **Same landmark confirmed (sim 0.75 / 44p)**; parallax guard keeps clean unwarped comparison |
| 7 | *Roman Holiday* (1953) GSV (Negative) | Pedestrian steps, no GSV | Unconfirmed | **Unconfirmed (`semantic_locked=False`) — zero false positive** |
| 8 | *La La Land* (2016), Pasadena Bridge | Twilight + new post-2016 wire fence | Unconfirmed | **Unconfirmed (sim 0.43) — honest** |
| 9 | Waibaidu Bridge (Baidu, Shanghai) | Baidu engine, embankment offset | 7 inl + tunnel | **Surface roads only, #1 exact bridge (`h=3°`), honestly unconfirmed** |
| 10 | *Crazy Stone* (2006, Baidu, Chongqing) | Baidu engine, underground tunnels | 6/6 underground tunnels | **6/6 surface streets outside Luohan Temple, honestly unconfirmed (wrong street)** |

<a id="explore-checks"></a>

## Part 3 — From a card to a second look, or from a place to a walk

These are targeted checks with a known neighbourhood and approximate bearing. They measure the
post-card experience. The text exchanges in the READMEs illustrate how to use the results.
The scripts produce the card, suggested actions, views and route. The host agent handles the reply.

### One scene, one capture

Run from the repository root, in a fresh case directory for outputs. The alignment below uses
the small image already in the repository. Imagery availability changes over time.

```bash
s=skills/kino-sleuth/scripts
mkdir -p case
uv run "$s/film.py" id --title "海街日记" --title "Our Little Sister" --year 2015 --out case/film.json
uv run "$s/reframe.py" align docs/cases/03-our-little-sister-thumb.png --at 35.309175,139.528891 --radius 20 --heading 286 --spread 25 --panos 3 --film-year 2015 --matcher sift --out case/align.json
```

Check the roof and sign, telephone box to the left and entrance railing on the alignment sheet.
After confirming the public location and those features, continue with the same case.

```bash
uv run "$s/setgate.py" --film case/film.json --align case/align.json --cue "Station roof and sign, left-side telephone box and entrance railing match the frame" --cue-side location --cue-weight 3 --access public --out case/setgate.json
uv run "$s/card.py" --pose case/align.json --setgate case/setgate.json --film case/film.json --explore-out case/explore.json --out case/card.png --title 海街日记 --scene "镰仓 · 极乐寺站" --lang zh
# Only after the fan asks to look around
uv run "$s/around.py" --pose case/align.json --setgate case/setgate.json --out case/around.json --sheet case/around.jpg --lang zh
```

| Input | Observed result |
|---|---|
| Gokurakuji thumbnail, 20 m search | 24/45 inliers, April 2015 capture. Card saved first. One question with actions `around`, `nearby`. The five directions in both JSON files matched. |
| Open film and reverse links | Same Google panorama and capture month, 280.9° → 100.9°. The station sign faces a wall with colourful notices. |
| Chicago thumbnail, 26 m search, historical and latest passes | May 2009 had 30/51 inliers, October 2026 had 15/28. Each sheet kept its own panorama. A separate grid pass with 14 inliers returned `skipped` and zero views. |
| Offline controls | Public 3D and site records yield `nearby` alone. Unverified, private, restricted, set and VFX cases withhold suggestions. A failed rerun clears the previous invitation. |

### From Central MTR to three public locations

```bash
uv run "$s/site.py" resolve "中環站" --country hk --budget 20 --json-out case/origin.json
uv run "$s/nearby.py" search --at 22.2816,114.159 --director "王家卫" --minutes 60 --start 2026-12-13T15:00+08:00 --lang zh --offline --map case/walk.svg --out case/nearby.json
```

Both Chinese and English examples generated the exact SVG files in [docs/cases](docs/cases/).
The director filter selected three public sites. The route used 967 m in straight lines and
44 minutes including stops. Opening the [walking link](https://www.google.com/maps/dir/?api=1&travelmode=walking&origin=22.281600%2C114.159000&destination=22.283306%2C114.153833&waypoints=22.280861%2C114.155706%7C22.281010%2C114.152510)
gave 1.3 km and 22 minutes walking. With three 10-minute visits that makes 52 minutes one way.
The linked estimate can change. The route has not been walked in person.

| Change to the query | Observed result |
|---|---|
| Combine 王家衛, 梁朝伟 and 1990–1999 | Three stops, all *Chungking Express* |
| Remove filters | Four scene records grouped into three stops. The escalator also has *The Dark Knight*. |
| Exclude Q766263, or select Nolan and Christian Bale | One stop at the escalator |
| Set the budget to 25 or 12 minutes | One stop or zero stops respectively |
| Enable online leads | A successful lookup included a broad Hong Kong pin, kept separate from the route. A timeout still produced all three sourced sites. |
| Filter by release year | Early live results lost dates during label lookup. Replaying the corrected Wikidata response matched *Chungking Express* in 1994 and excluded it for 1995–1999. |

`uv run --offline skills/kino-sleuth/tests/test_kino_sleuth.py` passed 88 tests and 25 subtests
with dependencies cached. This includes synthetic panorama projections, output permissions,
bilingual names, timing, invalid inputs and unavailable providers.
