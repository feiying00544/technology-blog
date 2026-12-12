---
name: visual-design-review
description: Review UI concepts and implementation evidence while keeping visual approval separate from pixel comparisons. Use for requested interface, layout, scene, or prefab changes.
---

# Visual Design Review

Use for requested UI or layout work from concept through implementation review. The skill itself does not authorize UI changes, image generation, browser access, or project edits.

## Concept approval

- Read the project's UI rules and identify the requested screens, states, viewports, assets, and interactions.
- Before implementation, have `gpt-6.1-terra` at `xhigh` prepare an implementable UI concept, when delegation is authorized and that model is available. Follow current user and project rules if they specify another permitted route.
- The main agent reviews the concept against the requested product direction and confirms it before implementation starts. If it is not approved, revise the concept; do not treat concept generation as permission to change the project. Implement only after the current user has authorized the UI change and applicable project gates are satisfied.
- The main agent retains control of the right-side in-app browser and final runtime acceptance. Use browser or editor controls only when the current user authorized them and the project rules permit them.

## Compare stable visual states

- Save the pre-change view, the approved concept, and the implementation view in the task's designated evidence location. Preserve prior evidence and do not overwrite it.
- Compare the same screen and state at the same viewport dimensions and device pixel ratio. Wait for fonts and assets to load, and capture animations at a consistent frame or stable point. Record any remaining differences in state.
- Inspect layout, text, font rendering, spacing, color, image quality, clipping, layering, and interaction states. Check the requested behavior in the appropriate running environment; a static image cannot establish interaction behavior.
- Pixel differences are signals for locating regressions and areas to inspect. They do not decide whether a design is aesthetically acceptable, and a regression check does not replace the main agent's design approval or runtime acceptance.

## Optional pixel comparison

When image comparison helps, resolve this `SKILL.md` to its physical file path, following links or junctions, then locate `../../tools/visual_compare.py` from the skill directory. Do not resolve the tool from the current working directory or assume the skill is installed in this repository. Confirm the helper and its Pillow dependency are available before use.

```powershell
$tool = 'AI\Codex\tools\visual_compare.py'
$before = 'C:\path\before.png' # Replace with existing image paths.
$after = 'C:\path\after.png'
$tag = [guid]::NewGuid().ToString('N')
$diff = Join-Path $env:TEMP "visual-diff-$tag.png"
$report = Join-Path $env:TEMP "visual-diff-$tag.json"
python -B $tool $before $after --threshold 12 --tile-size 64 --diff-output $diff --output $report
```

The tool normalizes EXIF orientation and rejects images with different resulting dimensions or animated images. It compares premultiplied-alpha channels and counts a channel as changed only when its absolute difference is strictly greater than `--threshold` (0–255). It creates new PNG and JSON outputs; choose unused output paths outside the source images and preserve them with the task evidence.

Review the generated diff image and the JSON change count, ratio, bounding box, and coarse regions against the actual screen. The report's `human_acceptance` is not assessed; do not present its metrics as design approval or as proof that layout, font, interaction, or runtime behavior is correct.
