# From a solved pose to standing instructions

A pose is a number; a visitor needs instructions.

## What the pose gives

- **Position** — the street-view car's position. The film camera stood within a few metres. Say
  "stand within N metres of this point", not "stand exactly here".
- **Heading** — the compass bearing of the frame centre. A phone's compass is good to about 10°, so
  give the bearing and a landmark to line up with.
- **Pitch** — how far the camera was tilted. A level frame is the normal case.
- **Field of view / focal length** — the 35 mm equivalent. A phone's main camera is about 24–28 mm;
  the card should say whether the frame needs a longer lens.
- **Roll** — the tilt of the frame. Anything above 5° is a dutch angle worth mentioning.

## Standing instructions

Write them as steps a person can follow on the spot:

1. Where to stand: a corner, a kerb, a plaza, the far side of a street. Use a fixed object.
2. Which way to face: the bearing, plus the thing to put in the centre of the frame.
3. How high: a tripod at eye height unless the frame shows otherwise.
4. What to exclude: the modern sign, the scaffolding, the parked van.
5. When: the season and time from `lightmatch.py`, if the light matters.

## Access and safety

- Is the spot public? A pavement, a plaza, a park, a station concourse, a museum hall.
- Is it private, a residence, a workplace, a closed set? Then the card stops at the nearest public
  point and says so. Do not send anyone through a gate.
- Is it safe? A road median, a platform edge, a cliff path, a roof, a construction site: say so.
- Is photography restricted? Some sites ban tripods or photography; mention it when the site's own
  rules say so.

## Light

`lightmatch.py --sun-rel` takes the sun's bearing relative to the camera heading. Read it from the
still: the direction the shadows fall, or which wall is lit. With `--elev` from the shadow length, the
script lists the days and times in the year that put the sun there. Without `--sun-rel` it still gives
sunrise, sunset and the golden hour for the spot.

## Several stills of one film

`route.py` orders the stops and prints distances and walking times. The distances are straight lines;
check the legs on a map for water, rail lines and closed grounds before promising a walking time.
For a walk starting from a place, use [nearby discovery](explore.md#nearby). The walk combines
verified public scenes across films. Keep raw Wikidata leads separate.
