<div align="center">

# 🎬 kino-sleuth

**Start with a movie still to find the camera and get a check-in card. Start with a landmark to plan a film walk. Built on [geo-sleuth](https://github.com/Oldcircle/geo-sleuth).**

<p align="center">
  <a href="README.md"><img alt="English" src="https://img.shields.io/badge/English-1f6feb?style=flat-square"></a>
  <a href="README.zh-CN.md"><img alt="Simplified Chinese" src="https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-dbeafe?style=flat-square"></a>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-yellow.svg"></a>
  <a href="https://www.python.org/downloads/"><img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-blue.svg"></a>
  <a href="https://agentskills.io"><img alt="Agent Skill: SKILL.md" src="https://img.shields.io/badge/Agent%20Skill-SKILL.md-8A2BE2.svg"></a>
  <a href="https://github.com/Oldcircle/geo-sleuth"><img alt="Built on: geo-sleuth" src="https://img.shields.io/badge/Built%20on-Oldcircle%2Fgeo--sleuth-f29441.svg"></a>
  <a href="CONTRIBUTING.md"><img alt="PRs welcome" src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg"></a>
</p>

<p align="center">
  <b>Works with</b><br>
  <a href="https://code.claude.com/docs/en/skills"><img alt="Claude Code" src="https://img.shields.io/badge/Claude%20Code-D97757?style=for-the-badge&logo=claude&logoColor=white"></a>
  <a href="https://developers.openai.com/codex/skills"><img alt="Codex" src="https://img.shields.io/badge/Codex-000000?style=for-the-badge"></a>
  <a href="https://cursor.com/docs/skills"><img alt="Cursor" src="https://img.shields.io/badge/Cursor-000000?style=for-the-badge&logo=cursor&logoColor=white"></a>
  <a href="https://geminicli.com/docs/cli/skills/"><img alt="Gemini CLI" src="https://img.shields.io/badge/Gemini%20CLI-1A73E8?style=for-the-badge&logo=googlegemini&logoColor=white"></a>
  <a href="https://opencode.ai/docs/skills/"><img alt="OpenCode" src="https://img.shields.io/badge/OpenCode-211E1E?style=for-the-badge&logo=opencode&logoColor=white"></a>
  <a href="https://docs.github.com/en/copilot/concepts/agents/about-agent-skills"><img alt="GitHub Copilot" src="https://img.shields.io/badge/GitHub%20Copilot-000000?style=for-the-badge&logo=githubcopilot&logoColor=white"></a>
  <br><sub>…and MiniMax Code, DeepSeek Harness, or any other agent that reads <code>SKILL.md</code> and runs shell commands.</sub>
</p>

<img src="docs/hero.png" width="880" alt="From a movie still of Our Little Sister (2015) to the matched Street View pose and satellite view wedge">

*Clean the frame. Check film records. Align local Street View or Baidu panorama tiles with RootSIFT + DINOv2 (or 3D landmark resection on rooftops). Emit a Bento check-in card — zero API keys.*

</div>

---

## Quick start

```bash
npx skills add DonkeyKing01/kino-sleuth
```

Pick your agent(s) when prompted (Codex, Claude Code, Cursor, Gemini CLI, OpenCode, GitHub Copilot — see [Installation](#installation) for manual & Windows PowerShell steps). Verify once if you cloned the repo:

```bash
uv run skills/kino-sleuth/scripts/doctor.py --network     # check tools, tzdata, browser, Wikipedia, Wikidata, GSV, Baidu, Esri & Overpass
uv run skills/kino-sleuth/tests/test_kino_sleuth.py       # 88 offline tests (zero network required)
```

### Start with a still or a place

| Ask your agent | What you get |
|---|---|
| Attach a still. “Where was this shot? I'd love to visit.” | The location, precision and check-in card first. A matched panorama adds the bearing, then/now comparison and lighting tips. |
| After the card, reply “Yes, go ahead.” | [Beyond the frame](#explore) shows the film direction, reverse, left, right and ultra-wide views from one panorama. |
| “I'm at Central MTR in Hong Kong. Give me a one-hour Wong Kar-wai walk.” | [Nearby](#nearby) starts directly with verified stops, sources, visit order and walking directions. |

After a verified public check-in, the agent asks once. A matched panorama makes looking behind the camera the first suggestion. A venue or 3D solution alone prompts a nearby search. Say “nearby” to switch or “both” to look around first. A card-only request, restricted access, a set or insufficient evidence ends the interaction at the result.

Extra imagery and nearby searches wait for your reply. See the [interaction and command guide](skills/kino-sleuth/references/explore.md).

`card.py` and `thennow.py` save lossless PNGs with standard compression by default. Add `--compact-png` to spend more time reducing file size while preserving the same pixels.

## Why kino-sleuth

- **One movie still, one check-in card.** Hand your agent a scene you love; get back where to stand, the compass heading and 35 mm equivalent focal length, historical vs. latest street view, golden-hour lighting, and a scannable map QR code.
- **Built directly on [Oldcircle/geo-sleuth](https://github.com/Oldcircle/geo-sleuth).** The upstream `geo-sleuth` runtime core (`scripts/`, `data/`, `regions/`, `references/`, MIT) is vendored under `skills/kino-sleuth/vendor/geo-sleuth/` (with upstream `SKILL.md` omitted so agent hosts register only `kino-sleuth`), supplying its evidence board, OSM corridors, DEM skylines, 3D landmark resection (`pose.py`), satellite tiles, and region packs beneath a dedicated cinema layer.
- **Set-vs-location discipline.** `setgate.py` weighs Wikipedia/Wikidata production facts, frame cues, and today's geometry before printing any coordinate, cleanly separating real locations, studio sets, VFX, and hybrid scenes.
- **Works across decades, colour grades, murals, and mainland China.** Both Google Street View (with legacy 2008–2013 tile-padding trimming) and Baidu Panoramas (local `qt=pdata` tile stitching + underground tunnel filtering) re-project locally. Fast RootSIFT + closed-form homography runs first; when age, dusk, snow, or new murals break pixel gradients, a lazy DINOv2 dense-patch RANSAC fallback steps in automatically.
- **Goes beyond roads.** On rooftops, steps, parks, and overlooks where Street View cars cannot drive, `kino-sleuth` drops seamlessly into vendored `pose.py` 3D resection and `terrain.py` DEM skylines — or compares against modern ground photos via `thennow.py --now-photo`.
- **Every number points at a file.** Zero API keys, zero accounts, zero paid services; native English and Chinese Bento cards (`--lang auto|en|zh`), with dual Amap + Google QR codes in mainland China and Google QR outside China.

## Cases

The first three cases cover still identification. Jump to [turning around at Gokurakuji](#explore) or [starting a film walk at Central](#nearby).

<table>
<tr>
<td width="33%" align="center"><a href="#1-the-dark-knight-2008-chicago-usa"><img src="docs/cases/01-dark-knight-thumb.png" alt="The Dark Knight (2008) Chicago street corner"></a></td>
<td width="33%" align="center"><a href="#2-infernal-affairs-2002-north-point-rooftop-hong-kong"><img src="docs/cases/02-infernal-affairs-thumb.png" alt="Infernal Affairs (2002) rooftop standoff over Victoria Harbour"></a></td>
<td width="33%" align="center"><a href="#3-our-little-sister-2015-gokurakuji-station-kamakura"><img src="docs/cases/03-our-little-sister-thumb.png" alt="Our Little Sister (2015) Gokurakuji Station in Kamakura"></a></td>
</tr>
<tr>
<td><b>1 · The Dark Knight (2008)</b><br><sub>24 s RootSIFT solve + 2008→2026 historical comparison &amp; 19% change map.</sub></td>
<td><b>2 · Infernal Affairs (2002)</b><br><sub>Rooftop beyond Street View → 7-point <code>pose.py</code> 3D resection + DEM skyline.</sub></td>
<td><b>3 · Our Little Sister (2015)</b><br><sub>±1 m triple SIFT lock + 2015→2024 comparison &amp; 19% foliage change map.</sub></td>
</tr>
<tr>
<td align="center"><b>80° E · 40 mm · ±10 m</b><br><sub>Chicago Loop, USA</sub></td>
<td align="center"><b>334° NW · 29 mm · H 100 m</b><br><sub>North Point, Hong Kong</sub></td>
<td align="center"><b>286° W · 37 mm · ±1 m</b><br><sub>Kamakura, Japan</sub></td>
</tr>
</table>

### 1. The Dark Knight (2008): Chicago, USA

A 16:9 exterior street corner from *The Dark Knight* (2008) with a foreground actor crossing the frame, green parking sign, masonry/glass façades, and distant Loop elevated rail.

**still → `still.py` → `film.py` (52 filming sentences) → `reframe.py` (24.0 s, 27–33 inliers) → `thennow.py` (2008-05 vs 2026-10) → `card.py`**

| Step | What ran | Output |
|---|---|---|
| **Film facts** | `film.py id --title "黑暗骑士" --title "The Dark Knight" --year 2008` | `Q163872`, Dir. Christopher Nolan, IMDb `tt0468569`, **52** filming sentences |
| **Pose solve** | `reframe.py align` around W Van Buren St & S Franklin St (12 panoramas) | **24.0 s**, **27 RootSIFT inliers** (`33` in `thennow`), `41.876838, -87.635190`, **80° E**, pitch **+4°**, **40 mm**, spread **±10 m** |
| **Then & Now** | `thennow.py --film-year 2008` (trims legacy 2008 GSV padding + DINOv2 pair alignment) | **2008-05 (+0y release year!)** vs **2026-10 (+18y)**, **19%** aligned edge change |
| **Gate & Card** | `setgate.py --access public` + `lightmatch.py` + `card.py` | `location` · `Visitable: Yes`, 3-panel Bento card + Google Maps QR |

<div align="center">
<img src="docs/cases/01-dark-knight-thennow.png" width="860" alt="The Dark Knight (2008) still vs 2008-05 vs 2026-10 Street View and 19% change map"><br>
<sub>Then vs. Now (<code>thennow.png</code>): 2008 film still, May 2008 Street View (+0y), October 2026 Street View (+18y), 50/50 blends, and 19% change map.</sub><br><br>
<img src="docs/cases/01-dark-knight-card-en.png" width="760" alt="The Dark Knight (2008) Bento check-in card"><br>
<sub>Bento check-in card (<code>card.png</code>): 3-panel comparison, satellite wedge, compass dial, 24h daylight bar, confidence pills, and QR navigation.</sub>
</div>

### 2. Infernal Affairs (2002): North Point Rooftop, Hong Kong

The iconic 2.39:1 anamorphic rooftop standoff from *Infernal Affairs* (《无间道》, 2002) overlooking Victoria Harbour and Kowloon. Street View cannot drive onto a 25th-floor roof, so `kino-sleuth` hands off directly to vendored `geo-sleuth`'s `terrain.py` and `pose.py`.

**still → `still.py` (2.39 scope) → `film.py` (Wikipedia confirms North Point Govt Offices rooftop) → `terrain.py` DEM skyline + `pose.py` 7-point 3D resection → `card.py`**

| Step | What ran | Output |
|---|---|---|
| **Film facts** | `film.py id --title "无间道" --title "Infernal Affairs" --year 2002` | `Q714057`, Dir. Andrew Lau & Alan Mak, cross-language Wikipedia confirms **North Point Government Offices rooftop** |
| **DEM & 3D pose** | `terrain.py view --overlay` + `pose.py solve` across 7 Victoria Harbour & Kowloon landmarks (Harbourfront Landmark, Laguna Verde, Beacon Hill, Lion Rock, Temple Hill) | `22.291529, 114.208150` (**89.7 m** from building centre, inside **±130 m** 95% radius), **334° NW**, **29 mm**, **H 100 m**, **RMS 8.9 px**, **+2.0° roll** |
| **Gate & Card** | `setgate.py --align pose.json --access restricted` + `card.py` | `Real Location · Restricted` (directs visitors to the public North Point Promenade nearby for the same Lion Rock skyline) |

<div align="center">
<img src="docs/cases/02-infernal-affairs-skyline.png" width="860" alt="7-landmark 3D resection reprojection on Infernal Affairs (2002) rooftop frame"><br>
<sub>7-landmark 3D resection reprojection (<code>pose.py solve</code>, 8.9 px RMS): observed markers (green <code>+</code>) vs. reprojected Harbourfront Landmark, Laguna Verde, Beacon Hill, Lion Rock, and Temple Hill (red <code>o</code>).</sub><br><br>
<img src="docs/cases/02-infernal-affairs-card-en.png" width="760" alt="Infernal Affairs (2002) Bento check-in card from 3D resection"><br>
<sub><code>card.py</code> consumes <code>pose.py</code> solved JSON natively, labelling provenance as 3D landmark resection with its 95% error radius and RMS.</sub>
</div>

### 3. Our Little Sister (2015): Gokurakuji Station, Kamakura

A 1.85 flat widescreen exterior from Hirokazu Kore-eda's *Our Little Sister* (《海街日记》, 2015) outside the wooden Enoden station in Kamakura, Japan.

**still → `still.py` → `film.py` → `reframe.py --film-year 2015` (29 inliers, ±1 m) → `thennow.py` (2015-09 vs 2024-07, 19% SIFT change map) → `card.py`**

| Step | What ran | Output |
|---|---|---|
| **Film facts** | `film.py id --title "海街日记" --title "Our Little Sister" --year 2015` | `Q19806501`, Dir. Hirokazu Kore-eda, IMDb `tt3756788`, Kamakura (`P840`) |
| **Pose solve** | `reframe.py align --film-year 2015` (auto-checked historical capture) | **29 RootSIFT inliers** on `2014-02` capture, `35.309175, 139.528891`, **286° W**, **37 mm**, spread **±1 m** |
| **Then & Now** | `thennow.py --film-year 2015` | **2015-09 (+0y, 17 inl)** vs **2024-07 (+9y, 20 inl)**; pure SIFT pair lock (**24 inl**) → **19%** change map pinpointing 9 years of cherry-tree growth |
| **Gate & Card** | `setgate.py --access public` + `lightmatch.py` + `card.py` | `Real Location · Visitable`, 3-panel Bento card + Google Maps QR |

<div align="center">
<img src="docs/cases/03-our-little-sister-thennow.png" width="860" alt="Our Little Sister (2015) still vs 2015-09 vs 2024-07 Gokurakuji Station and 19% change map"><br>
<sub>Then vs. Now (<code>thennow.png</code>): 2015 film still, September 2015 (+0y), July 2024 (+9y), blends, and pure-SIFT 19% change map highlighting the grown cherry tree.</sub><br><br>
<img src="docs/cases/03-our-little-sister-card-en.png" width="760" alt="Our Little Sister (2015) Bento check-in card"><br>
<sub>English Bento check-in card for Gokurakuji Station (<code>±1 m</code> spread, 286° W compass dial, Kamakura golden-hour bar, QR code).</sub>
</div>

<a id="explore"></a>

### 4. Beyond the frame · What was behind the camera in Our Little Sister?

> **You**　Where was this shot taken?<br>
> **Kino**　Gokurakuji Station in Kamakura. Your card and then/now comparison are above. **Want to turn 180° and see what faces the station?** You can also say “nearby” to find other locations.<br>
> **You**　Yes, go ahead.<br>
> **Kino**　The station sign and red postbox are in front of you. Turn around and a row of colourful notices lines the wall. The arrows on the blue and yellow signs point in opposite directions.

[Film direction](https://www.google.com/maps/@?api=1&map_action=pano&pano=UQetsn-flX-EhIX3fz7qGA&viewpoint=35.309177%2C139.528906&heading=280.9&pitch=4.2&fov=48.8)　·　[Turn 180°](https://www.google.com/maps/@?api=1&map_action=pano&pano=UQetsn-flX-EhIX3fz7qGA&viewpoint=35.309177%2C139.528906&heading=100.9&pitch=0&fov=90)　·　[Left](https://www.google.com/maps/@?api=1&map_action=pano&pano=UQetsn-flX-EhIX3fz7qGA&viewpoint=35.309177%2C139.528906&heading=190.9&pitch=0&fov=90)　·　[Right](https://www.google.com/maps/@?api=1&map_action=pano&pano=UQetsn-flX-EhIX3fz7qGA&viewpoint=35.309177%2C139.528906&heading=10.9&pitch=0&fov=90)　·　[Ultra wide](https://www.google.com/maps/@?api=1&map_action=pano&pano=UQetsn-flX-EhIX3fz7qGA&viewpoint=35.309177%2C139.528906&heading=280.9&pitch=4.2&fov=100)

![Five bearings and visible details at Gokurakuji Station](docs/cases/04-gokurakuji-en.svg)

Open the links to explore the same **April 2015** Google panorama. This run matched the thumbnail from case 3 with the station as a starting point. The film direction is 280.9° and the reverse is 100.9°. The diagram previews the five-view image you get locally. The observations describe the capture date. Maps may switch dates when a panorama expires.

Try the Chicago corner from *The Dark Knight* too. Look back from the matched positions in [May 2009](https://www.google.com/maps/@?api=1&map_action=pano&pano=O2EaosImAf-LAiNyXZc3kA&viewpoint=41.876814%2C-87.635212&heading=261.3&pitch=0&fov=90) and [October 2026](https://www.google.com/maps/@?api=1&map_action=pano&pano=zP1gznr319x7bjAB8ZBJJA&viewpoint=41.876838%2C-87.635190&heading=259.2&pitch=0&fov=90).

<a id="nearby"></a>

### 5. Nearby · A Chungking Express walk from Central MTR

> **You**　I'm at Central MTR in Hong Kong. I have an hour from 3 pm to visit Wong Kar-wai locations.<br>
> **Kino**　Walk to [Lan Kwai Fong](https://en.wikipedia.org/wiki/Chungking_Express#Production), visit the [Mid-Levels Escalator](https://www.discoverhongkong.com/eng/place-to-go/travel.guide-central-mid-levels-escalator.html), then head to [Graham Street Market](https://www.discoverhongkong.com/tc/themed-travel/hong-kong-good-take/love.html). All three appear in *Chungking Express*. Allow ten minutes at each stop and finish around 3:52 pm.

[Open walking directions](https://www.google.com/maps/dir/?api=1&travelmode=walking&origin=22.281600%2C114.159000&destination=22.283306%2C114.153833&waypoints=22.280861%2C114.155706%7C22.281010%2C114.152510). Maps showed 1.3 km and 22 minutes on foot in this check, or **52 minutes** one way including stops. The preliminary plan below uses straight-line distances. Crossings, hills and detours add time.

![Three stops from Central MTR, 967 m in straight lines and an estimated 44 minutes including stops](docs/cases/05-central-en.svg)

These are public filming sites. Clear the director filter to see *The Dark Knight* at the same escalator, counted as one stop. Filter by director, actor or release year, or save verified scenes locally. Online leads stay separate. Only the [verified sample](skills/kino-sleuth/data/public-scenes.json) and the local records you specify enter the walk.

<details>
<summary>Reproduce the route offline from the repository root</summary>

```bash
uv run skills/kino-sleuth/scripts/nearby.py search --at 22.2816,114.159 --director "Wong Kar-wai" --minutes 60 --start 2026-12-13T15:00+08:00 --lang en --offline --map walk.svg --out nearby.json
```

</details>

---

## Installation

`kino-sleuth` is a standard single-skill [Agent Skill](https://agentskills.io) packaged under `skills/kino-sleuth/` (with `agents/openai.yaml` for Codex and no nested vendored `SKILL.md`, so every host displays a clean single **Kino Sleuth** entry).

### One-command install (recommended)

```bash
# Six agents, user-wide:
npx skills add DonkeyKing01/kino-sleuth -g -a claude-code -a codex -a cursor -a gemini-cli -a opencode -a github-copilot -y

# Codex only (macOS / Linux / Windows PowerShell):
npx skills add DonkeyKing01/kino-sleuth -g -a codex -y
```

### Claude Code plugin marketplace

```text
/plugin marketplace add DonkeyKing01/kino-sleuth
/plugin install kino-sleuth@kino-sleuth
```

### DeepSeek Harness

```bash
npx skills add DonkeyKing01/kino-sleuth --skill kino-sleuth --agent universal --yes
```

Add `--global` to install into `~/.agents/skills/kino-sleuth/` for all projects.

### Manual install (copy `skills/kino-sleuth/`, not the repo root)

> Always install only the `skills/kino-sleuth/` subfolder into your agent's skills directory (not the outer repository root containing `plugin.json`), so Codex and other hosts display a single clean **Kino Sleuth** skill without duplicate prefixes.

**macOS / Linux:**

```bash
git clone https://github.com/DonkeyKing01/kino-sleuth /tmp/kino-sleuth-repo
mkdir -p ~/.agents/skills ~/.claude/skills
rm -rf ~/.agents/skills/kino-sleuth
cp -r /tmp/kino-sleuth-repo/skills/kino-sleuth ~/.agents/skills/kino-sleuth
ln -sfn ~/.agents/skills/kino-sleuth ~/.claude/skills/kino-sleuth    # Claude Code
```

**Windows (PowerShell):**

```powershell
git clone https://github.com/DonkeyKing01/kino-sleuth "$env:TEMP\kino-sleuth-repo"
New-Item -ItemType Directory -Force "$HOME\.agents\skills" | Out-Null
Remove-Item -Recurse -Force "$HOME\.agents\skills\kino-sleuth" -ErrorAction SilentlyContinue
Copy-Item -Recurse "$env:TEMP\kino-sleuth-repo\skills\kino-sleuth" "$HOME\.agents\skills\kino-sleuth"
# If your Codex build reads ~/.codex/skills instead of ~/.agents/skills:
# Remove-Item -Recurse -Force "$HOME\.codex\skills\kino-sleuth" -ErrorAction SilentlyContinue
# Copy-Item -Recurse "$env:TEMP\kino-sleuth-repo\skills\kino-sleuth" "$HOME\.codex\skills\kino-sleuth"
```

| Agent | User-level skills dir | Project-level skills dir |
|---|---|---|
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/` | `.claude/skills/` |
| [Codex](https://developers.openai.com/codex/skills) | `~/.agents/skills/` (or `~/.codex/skills/`) | `.agents/skills/` |
| [Cursor](https://cursor.com/docs/skills) | `~/.cursor/skills/` or `~/.agents/skills/` | `.cursor/skills/` or `.agents/skills/` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `~/.gemini/skills/` or `~/.agents/skills/` | `.gemini/skills/` or `.agents/skills/` |
| [OpenCode](https://opencode.ai/docs/skills/) | `~/.config/opencode/skills/` or `~/.agents/skills/` | `.opencode/skills/` or `.agents/skills/` |
| [GitHub Copilot](https://docs.github.com/en/copilot/concepts/agents/about-agent-skills) | `~/.copilot/skills/` or `~/.agents/skills/` | `.github/skills/` or `.agents/skills/` |
| [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md) | `~/.dsh/skills/` or `~/.agents/skills/` | `.dsh/skills/` or `.agents/skills/` |
| MiniMax Code | `~/.minimax/skills/` | — |

## How it works

`kino-sleuth` adds a film-domain workflow on top of `geo-sleuth`'s three-layer architecture: scripts collect facts, compute geometry and rank candidates; the model inspects the top visual sheets and decides.

```mermaid
flowchart LR
  A["Movie still"] --> B["still.py<br/>strip bars · mask subs/logos · format &amp; grain"]
  B --> C["intake.py (geo-sleuth) + film.py<br/>reverse search · OCR · Wikipedia &amp; Wikidata"]
  C --> D["geo-sleuth core<br/>board.py · poi.py · osm.py · tiles.py · sat_scan.py"]
  D --> E{"Street view<br/>covers spot?"}
  E -->|Yes| F["reframe.py (+ lazy _dino.py)<br/>Google / Baidu local tiles · RootSIFT + DINOv2"]
  E -->|3D skyline| G["pose.py / terrain.py (geo-sleuth)<br/>3D landmark resection · DEM skylines"]
  E -->|Rebuilt / off-road| S["site.py<br/>confirmed venue pin · ±radius · approx. bearing"]
  F --> H["setgate.py<br/>location · hybrid · studio-set · vfx"]
  G --> H
  S --> H
  H --> I["thennow.py<br/>historical vs latest capture · or --now-photo"]
  I --> J["lightmatch.py · card.py · route.py<br/>golden hour · EN/ZH Bento card · walking route"]
  J -.-> K["One optional question after delivery"]
  K -.-> L["around.py · beyond the frame"]
  K -.-> M["nearby.py · film locations and walks"]
  N["Landmark or map pin"] --> M
```

| Layer | Who | Tools |
|---|---|---|
| **Frame reading**: letterbox/white margins, subtitles, watermarks, aspect ratio, grain | Script measures, model reads | `still.py` |
| **Film facts**: title disambiguation, Wikidata IDs & P915/P840, cross-language Wikipedia filming sentences | Script | `film.py` |
| **Candidate place**: evidence board, OCR, reverse search, OSM, satellite CLIP scan, DEM skylines | Vendored `geo-sleuth` ranks, model judges | `vendor/geo-sleuth/scripts/*` |
| **Pose / Site (3-tier ladder)**: Street View (`reframe.py`), 3D resection (`pose.py`), or confirmed filming site (`site.py`) | Script resolves, model verifies by eye | `reframe.py`, `_dino.py`, `vendor/.../pose.py`, `site.py` |
| **Set-vs-location gate**: weighs film records, frame cues, and geometry coverage | Script weighs, model supplies frame cues | `setgate.py` |
| **Then/now & delivery**: historical comparison, lighting windows, bilingual Bento card, multi-still route | Script | `thennow.py`, `lightmatch.py`, `card.py`, `route.py` |

## Toolbox

### Film-layer scripts (`scripts/`)

| What it does | Script |
|---|---|
| Local & network health diagnostics (tools, browser, Wikipedia, Wikidata, GSV, Baidu, Esri, DINOv2 cache) | `doctor.py` |
| Strip black/white screenshot margins, detect/mask subtitle bands (`--no-sub`), measure aspect ratio, colour, grain, pixel grid | `still.py` |
| Film ID with batch disambiguation, Wikidata P915/P840 facts, cross-language Wikipedia filming sentences, `films-at` SPARQL | `film.py` |
| Local equirectangular tile projection (Google + Baidu with tunnel filter & legacy padding trim), RootSIFT + homography recovery + `--focus` + `--film-year` | `reframe.py` |
| Lazy-loaded DINOv2 (`facebook/dinov2-small`) global + dense-patch RANSAC matcher for hard cross-decade/dusk/mural/snow stills | `_dino.py` |
| Tier-3 confirmed filming-site geocoder (`resolve` via global OSM Nominatim + optional mainland 360 Maps) and pinner (`pin` with `--look-toward` bearing) | `site.py` |
| Real location vs studio set vs VFX vs hybrid gate (`nearest_pano_dist_m` coverage separation + `visitable_status`) | `setgate.py` |
| Historical vs latest street-view comparison + change map (with DINOv2 pair alignment) and pedestrian `--now-photo` mode | `thennow.py` |
| Matching sun-azimuth dates, sunrise/sunset, morning & evening golden hours (accepts `align.json`, `pose.py` JSON, or heading-optional `site.json`) | `lightmatch.py` |
| Bento-grid EN/ZH check-in card (`--lang auto|en|zh`): 3× vector compass/FOV dial, 24h daylight bar, confidence pills, QR navigation for verified public stops (Amap + Google in mainland China; Google outside China) | `card.py` |
| Beyond the frame, five views of one matched panorama and directional links | `around.py` |
| Nearby filming locations, local collection, timed walks and SVG route maps | `nearby.py` |
| Multi-still walking itinerary with unverified-pose filtering, adaptive satellite wedges, Google Maps & Amap links | `route.py` |
| End-to-end runner (`tools/run_case.sh`) and seeded random-still validation harness (`tools/random_stills.py`) | `tools/` |

### Vendored `geo-sleuth` core (`skills/kino-sleuth/vendor/geo-sleuth/`)

Vendored runtime core of [`Oldcircle/geo-sleuth`](https://github.com/Oldcircle/geo-sleuth) (`commit 4f62919`, MIT; upstream `SKILL.md` omitted so agent hosts register only `kino-sleuth`), supplying 20+ core geolocation tools: `intake.py`, `ocr.py`, `revimg.py`, `board.py`, `clues.py`, `regions.py`, `poi.py`, `gazetteer.py`, `osm.py`, `tiles.py`, `sat_scan.py`, `gsv.py`, `baidu_pano.py`, `match.py`, `sun.py`, `terrain.py`, `pose.py`, `geo.py`, `evidence.py`.

## Benchmarks

### 1. Real-movie stress test (12 films across 4 continents)

Before adding the lazy DINOv2 fallback, legacy GSV padding trim, Baidu tunnel filter, and `pose.py` resection bridge, pure RootSIFT solved **1 of 4** street-view-covered real film scenes. After upgrading, every solvable scene locked accurately with **0 false positives** across all negative/obstructed controls (full logs in [`VALIDATION.md`](VALIDATION.md)):

| # | Film still | Challenge | RootSIFT only | Current `kino-sleuth` |
|---|---|---|---|---|
| 1 | *The Dark Knight* (2008), Chicago | 18y gap, legacy 2008 GSV, actor | 222 s, no 2008 then/now | **24 s (9.3×)**, SIFT locked + **2008→2026 change map (19%)** |
| 2 | *Infernal Affairs* (2002), Hong Kong | 25F rooftop beyond Street View | No Street View | **Solved via `pose.py` + `terrain.py` (7 pts, RMS 8.9 px, 334° NW)** |
| 3 | *Our Little Sister* (2015), Kamakura | 10y gap, seasonal foliage | — | **Solved (`±1 m`, 29 SIFT inl) + 2015→2024 SIFT change map (19%)** |
| 4 | *Forrest Gump* (1994), Monument Valley | 31y gap, bilingual subs, white margins | 13 inliers (rejected) | White margins stripped; **solved (`232°`, sim 0.84 / 43p) + 2008→2025 change map (8%)** |
| 5 | *Before Sunrise* (1995), Vienna | 30y gap, 2 foreground actors | 6 inliers (wrong building) | **Solved (`130° / 0°`, exact Zollamtssteg bridge + lion statue, sim 0.69 / 20p)** |
| 6 | *Joker* (2019), Bronx Stairs | +28° steep pitch, **painted rainbow mural** | 4 inliers (wrong brick wall) | **Solved (`278° / +28° / 89°`, Trekker stairs through mural, sim 0.70 / 36p)** |
| 7 | *Inception* (2010), Paris | Top 55% CGI folding sky | 7 inliers, 204 s | **Exact Rue Bouchut ranked #1** (`52 s` with `--focus`); conservatively unconfirmed |
| 8 | *Roman Holiday* (1953) `--now-photo` | 71y gap, colourised grain vs 2024 photo | 0 inliers | **Same landmark confirmed (sim 0.75 / 44p)**; parallax guard keeps clean unwarped sheet |
| 9 | *Roman Holiday* (1953) GSV *(negative)* | Pedestrian steps, no GSV | Unconfirmed | **Unconfirmed (`semantic_locked=False`) — 0 false positive** |
| 10 | *La La Land* (2016), Pasadena Bridge | Twilight + post-2016 wire fence | Unconfirmed | **Unconfirmed (sim 0.43) — honest** |
| 11 | Waibaidu Bridge *(Baidu, Shanghai)* | Baidu engine, embankment offset | 7 inliers + tunnel | **Surface roads only, #1 exact bridge**, honestly unconfirmed |
| 12 | *Crazy Stone* (2006) *(Baidu, Chongqing)* | Baidu engine, underground tunnels | 6/6 underground tunnels | **6/6 surface streets outside Luohan Temple**, honestly unconfirmed |

### 2. Operator & regression checks

| Check | Scope | Result |
|---|---|---|
| Baidu local tile solver (`qt=pdata`) | Shanghai North Suzhou Creek Rd truth `100°/0°/60°` & `250°/+5°/45°` | Recovered **`100°/0°/60°`** (1,347 inl, 28.7 s) & **`251°/+4°/45°`** (1,432 inl, 30.8 s) |
| Legacy 2008 GSV padding trim | May 2008 Chicago pano `240w8twzjMypFFbNHBIYUQ` (`3328×1664` in `4096×2048`) | North calibration inliers **242 → 1,646** (6.8×); zero black `zoom=4` renders |
| Offline suite | `uv run skills/kino-sleuth/tests/test_kino_sleuth.py` | **88 / 88 passed**, including follow-up eligibility, bearings, filters, deduplication and timed walks |
| Cross-hemisphere & HK/CN routing | Sydney `-33.8568,151.2153`, Hong Kong → GSV + Google QR, Shanghai → Baidu + dual Amap/Google QR | All passed cleanly |

## Requirements and setup

- **Python 3.10+**, [`uv`](https://docs.astral.sh/uv/), and **`curl`**. Each script declares minimal PEP 723 dependencies (`film.py` and `setgate.py` need zero third-party packages; `lightmatch.py`, `doctor.py`, and `tests/test_kino_sleuth.py` bundle `tzdata` automatically across all platforms; `still.py` includes `pillow-heif` for HEIC/AVIF screenshots; `card.py` uses pure-Python `segno` for QR codes).
- **Reverse image search**: local Google Chrome, with automatic fallback to Playwright Chromium (`uvx playwright install chromium`; Linux: `uvx playwright install --with-deps chromium`).
- **DINOv2 fallback (`_dino.py`)**: runs on CUDA → MPS → CPU (`GEO_DEVICE=cpu|cuda|mps` overrides). Loaded lazily only when RootSIFT falls below 15 inliers; pass `--matcher sift` to keep runs purely lightweight. Shares `~/.cache/huggingface` with vendored `match.py`.

Run setup diagnostics and offline tests from the repository root (or inside `skills/kino-sleuth/`):

```bash
uv run skills/kino-sleuth/scripts/doctor.py
uv run skills/kino-sleuth/scripts/doctor.py --network
uv run skills/kino-sleuth/tests/test_kino_sleuth.py
```

### Troubleshooting

| Symptom | Next step |
|---|---|
| `uv` or `curl` not found | Install the missing tool, reopen the terminal, rerun `scripts/doctor.py`. |
| Wikipedia or Wikidata rate-limits | Replies are cached for 7 days under `.kino-cache/wikipedia/`. Pass `--langs en` or retry after a brief pause. |
| Mainland China vs. Hong Kong / Macau / Taiwan | `--engine auto` uses Baidu Panoramas (and dual Amap + Google QR) in mainland China, and Google Street View (with Google QR) in Hong Kong, Macau, Taiwan, and overseas. |
| Underground tunnels returned in Chinese cities | Tunnels (`隧道`) are skipped by default; pass `--include-tunnels` only for tunnel scenes. |
| Pose fails on rooftops / steps / plazas / parks | Check `nearest_pano_dist_m` in `align.json`; switch to vendored `pose.py` / `terrain.py` for 3D resection or `thennow.py --now-photo` for a visual comparison. |
| Foreground actors or CGI sky dominate the frame | Pass `--focus x0,y0,x1,y1` (full-frame inclusion mask) or `--skip x0,y0,x1,y1` measured from `still/frame_grid.jpg`. |
| Black satellite tiles on the check-in card | `card.py` and `route.py` automatically fall back from Google satellite tiles to Esri World Imagery. |

## Roadmap

- [ ] CI matrix running `tests/test_kino_sleuth.py` on Linux, macOS, and Windows
- [ ] Optional shot-boundary helper to extract candidate exterior frames from user-supplied local video clips
- [ ] Expanded multi-region blind benchmark suite

## Contributing

Issues and pull requests are welcome — see [`CONTRIBUTING.md`](CONTRIBUTING.md). Keep `skills/kino-sleuth/vendor/geo-sleuth/` unmodified (upstream fixes belong at [Oldcircle/geo-sleuth](https://github.com/Oldcircle/geo-sleuth)) and verify every change with `uv run skills/kino-sleuth/tests/test_kino_sleuth.py`.

## Acknowledgements

- **[`Oldcircle/geo-sleuth`](https://github.com/Oldcircle/geo-sleuth)** (MIT License, Copyright © 2026 Oldcircle) — the foundational photo-geolocation agent skill that `kino-sleuth` is built upon. Its complete core (`board.py`, `intake.py`, `gsv.py`, `baidu_pano.py`, `tiles.py`, `sun.py`, `terrain.py`, `pose.py`, `osm.py`, `sat_scan.py`, `match.py`, and region packs) is vendored unmodified under `skills/kino-sleuth/vendor/geo-sleuth/`. See [`NOTICE.md`](NOTICE.md).
- **Wikipedia & Wikidata** contributors (CC BY-SA 4.0 / CC0) for film production facts and filming-location records.
- **OpenStreetMap** contributors (ODbL), **AWS Terrain Tiles**, and **Esri World Imagery** for open geographic context, elevation data, and fallback satellite tiles.
- **Meta AI (DINOv2)** and **OpenAI (CLIP)** for open vision backbones.

## License

MIT License — see [`LICENSE`](LICENSE) and [`NOTICE.md`](NOTICE.md) (preserving both `Oldcircle` and `kino-sleuth` copyright notices).

The [original English and Chinese SVGs](docs/cases/) for cases 4 and 5 are by the kino-sleuth contributors, released under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). Street View links open Google Maps.

<sub>**Responsible use:** Respect private property, residents, and on-site photography rules when visiting any filming location.</sub>
