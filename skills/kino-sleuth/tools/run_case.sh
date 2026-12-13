#!/usr/bin/env bash
# Run the machine steps of one case end to end: pose, gate, then/now, light, card.
#
#   tools/run_case.sh <case-dir> <lat,lon> <film-year> [radius] [heading] [spread]
#
# <case-dir> must already contain still/still.json (from still.py) and film.json (from film.py), and may
# contain cues.txt (one "side|weight|text" per line for setgate.py) and notes.md (for the card).
# Every step writes its own files next to those, so a failure is visible in the directory.
set -u
if [ "$#" -lt 3 ]; then
  echo "usage: $0 <case-dir> <lat,lon> <film-year> [radius] [heading] [spread]" >&2
  exit 2
fi
CASE="$1"; AT="$2"; YEAR="$3"; RADIUS="${4:-60}"; HEADING="${5:-}"; SPREAD="${6:-40}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
S="$HERE/scripts"
STILL="$CASE/still/frame.jpg"
PY_BIN="$(command -v python3 || command -v python || echo "uv run python")"

# A rerun may fail before either of these outputs is refreshed. Fail closed.
printf '%s\n' '{"actions":[]}' > "$CASE/explore.json" || exit 1
printf '%s\n' '{}' > "$CASE/setgate.json" || exit 1

ALIGN=("$S/reframe.py" align "$STILL" --at "$AT" --radius "$RADIUS" --film-year "$YEAR"
       --still-json "$CASE/still/still.json" --out "$CASE/align.json")
[ -n "$HEADING" ] && ALIGN+=(--heading "$HEADING" --spread "$SPREAD")

echo "== pose"; uv run "${ALIGN[@]}" || exit 1

echo "== gate"
GATE=("$S/setgate.py" --film "$CASE/film.json" --align "$CASE/align.json")
if [ -f "$CASE/cues.txt" ]; then
  while IFS='|' read -r side weight text; do
    [ -z "${side:-}" ] && continue
    GATE+=(--cue "$text" --cue-side "$side" --cue-weight "$weight")
  done < "$CASE/cues.txt"
fi
ACCESS="$(cat "$CASE/access.txt" 2>/dev/null || echo unknown)"
uv run "${GATE[@]}" --access "$ACCESS" --out "$CASE/setgate.json" || exit 1

echo "== then/now"
THEN_OK=0
uv run "$S/thennow.py" "$STILL" --pose "$CASE/align.json" --film-year "$YEAR" --out "$CASE/thennow.json" && THEN_OK=1

echo "== light"
LIGHT=("$S/lightmatch.py" --out "$CASE/light.json")
POSE_OK="$($PY_BIN -c 'import json,sys; b=json.load(open(sys.argv[1])).get("best",{}); print(1 if b.get("inliers",0)>=15 or b.get("semantic_locked") else 0)' "$CASE/align.json" 2>/dev/null || echo 0)"
if [ "$POSE_OK" = "1" ]; then
  LIGHT+=(--pose "$CASE/align.json")
elif [ -f "$CASE/site.json" ]; then
  LIGHT+=(--pose "$CASE/site.json")
else
  LIGHT+=(--at "$AT")
  [ -n "$HEADING" ] && LIGHT+=(--heading "$HEADING")
fi
SUNREL="$(cat "$CASE/sun_rel.txt" 2>/dev/null || echo)"
[ -n "$SUNREL" ] && LIGHT+=(--sun-rel "$SUNREL")
if [ -f "$CASE/tz.txt" ]; then
  TZ_VAL="$(tr -d '[:space:]' < "$CASE/tz.txt")"
  [ -n "$TZ_VAL" ] && LIGHT+=(--tz "$TZ_VAL")
fi
LIGHT_OK=0
uv run "${LIGHT[@]}" && LIGHT_OK=1

echo "== card"
CARD=("$S/card.py" --film "$CASE/film.json" --still "$CASE/still/still.json" --pose "$CASE/align.json"
      --setgate "$CASE/setgate.json" --explore-out "$CASE/explore.json" --out "$CASE/card.png")
[ "$LIGHT_OK" = 1 ] && CARD+=(--light "$CASE/light.json")
[ -f "$CASE/site.json" ] && CARD+=(--site "$CASE/site.json")
if [ "$THEN_OK" = 1 ] && [ -f "$CASE/thennow.json" ] && $PY_BIN -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if not d.get("error") else 1)' "$CASE/thennow.json" 2>/dev/null; then
  CARD+=(--thennow "$CASE/thennow.json")
fi
[ -f "$CASE/notes.md" ] && CARD+=(--notes "$CASE/notes.md")
[ -f "$CASE/scene.txt" ] && CARD+=(--scene "$(cat "$CASE/scene.txt")")
uv run "${CARD[@]}" || exit 1
echo "== done: $CASE"
