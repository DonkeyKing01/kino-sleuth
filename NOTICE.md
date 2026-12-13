# NOTICE

kino-sleuth is a derivative work of **geo-sleuth** (https://github.com/Oldcircle/geo-sleuth), MIT License,
Copyright (c) 2026 Oldcircle.

## What is vendored

`skills/kino-sleuth/vendor/geo-sleuth/` is an **unmodified copy** of `skills/geo-sleuth/` from the upstream repository at

    commit 4f62919e0df45241148ccdd681bf51521a644534 (2026-12-02)

plus the upstream `LICENSE` and a file `UPSTREAM_COMMIT` recording that commit. Nothing inside
`skills/kino-sleuth/vendor/geo-sleuth/` was edited; `diff -r` against a fresh clone of that commit is empty.

## What is new

Everything outside `vendor/` is new work by the kino-sleuth contributors and is released under the same MIT terms:

| Path | Purpose |
|---|---|
| `SKILL.md` | The film-still workflow: film identification, set-vs-location gate, camera pose, then/now, check-in card |
| `scripts/doctor.py` | Environment, browser, DINOv2 cache, and endpoint health diagnostics |
| `scripts/_vendor.py` | Import bootstrap for the vendored scripts and shared HTTP/cache/date/coordinate helpers |
| `scripts/_dino.py` | Lazy-loaded DINOv2 global + dense-patch semantic-geometric matcher (invoked only when RootSIFT < 15 inliers) |
| `scripts/still.py` | Still clean-up: black/white letterbox crop, subtitle/watermark masks, aspect-ratio and film-stock readings |
| `scripts/film.py` | Film identification and cross-language production facts (Wikidata + Wikipedia), films-shot-here lookup |
| `scripts/setgate.py` | Real location vs studio set vs VFX verdict from film facts, frame cues and geometry |
| `scripts/reframe.py` | Camera pose by local panorama tile projection (Google & Baidu), RootSIFT + closed-form homography + DINOv2 fallback |
| `scripts/thennow.py` | Then/now comparison at the solved pose (historical vs latest captures) or against a modern reference photo |
| `scripts/lightmatch.py` | Dates, golden hours and sun windows that reproduce the still's lighting |
| `scripts/card.py` | Dynamic-height check-in card for a fan visiting the spot |
| `scripts/route.py` | Walking itinerary across several verified stills of one film |
| `scripts/around.py` | Five directions and local reprojection from one verified panorama |
| `scripts/nearby.py`, `scripts/_walk.py` | Local scene library, nearby discovery, visit planning and SVG rendering |
| `data/public-scenes.json` | Starter catalogue with film and coordinate sources attached to each record |
| `references/*.md` | Method notes and worked examples |
| `tests/test_kino_sleuth.py` | Offline unit tests covering all core modules |
| `tools/random_stills.py` | Validation harness: seeded random stills for end-to-end tests (not part of the fan workflow) |
| `tools/run_case.sh` | Runs steps 4–8 end to end for a prepared case directory |

## Terms of the upstream license that apply here

The MIT License requires the copyright notice and permission notice to be included in all copies or
substantial portions of the Software. `LICENSE` in this folder carries both notices, and
`vendor/geo-sleuth/LICENSE` keeps the upstream notice next to the vendored code.

## Third-party data and services

The scripts query public endpoints that need no key (Wikidata, Wikipedia, OpenStreetMap Overpass,
Google Street View and satellite tiles, Esri World Imagery, Baidu image search / panoramas), following
the same access patterns as upstream geo-sleuth. Optional DINOv2 fallback reuses `facebook/dinov2-small`
already cached by vendored `match.py`. Movie stills are copyrighted by their owners; this skill analyses
stills the user supplies and never redistributes them.

### Exploration examples

The kino-sleuth contributors created the [English](docs/cases/04-gokurakuji-en.svg) and
[Chinese](docs/cases/04-gokurakuji-zh.svg) direction diagrams and the [English](docs/cases/05-central-en.svg)
and [Chinese](docs/cases/05-central-zh.svg) route diagrams. These four original SVGs are released
under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). The files are their own sources.
The direction diagrams use bearings from the local alignment. The route diagrams come from
[`_walk.py`](skills/kino-sleuth/scripts/_walk.py) and [sourced public site records](skills/kino-sleuth/data/public-scenes.json).
The new cases link to third-party imagery and walking directions on Google Maps. Those providers
retain their rights to the linked content.
