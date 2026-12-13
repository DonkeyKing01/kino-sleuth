# Beyond the frame

The commands below run from the skill folder. Quote paths and replace example files with the
current case. Each check-in uses its own pose, gate, film and output directory.

When delivering the card, pass `--explore-out explore.json` to `card.py`. Read the returned actions
after the card is complete. Use the invitation once, as described in [SKILL.md](../SKILL.md).
For `["around"]`, a “yes” or “好” requests the five-view sheet. For `[]`, finish with the card.

```bash
uv run scripts/around.py --pose align.json --setgate setgate.json --lang zh --out around.json --sheet around.jpg
```

- Reuse the visually checked, north-calibrated street panorama. Check the gate for the **same**
  scene and public access. A site pin or 3D solve alone cannot supply a panorama.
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
