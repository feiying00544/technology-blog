---
name: visual-design-review
description: Evaluate UI concepts, layouts, visual scene or prefab changes, and implementation screenshots. Use for design review or visual acceptance, including read-only audits.
---

# Visual Design Review

Use for requested UI or layout work from concept through implementation review. The skill itself does not authorize UI changes, image generation, browser access, or project edits.

## Concept approval

- Read the project's UI rules and identify the requested screens, states, viewports, assets, and interactions.
- For a review of existing work, report findings and evidence gaps directly. Do not require a new concept or implementation for an audit or a logic-only fix with no visual change.
- For implementation, reuse an approved concept if it still covers the requested change. Otherwise establish layout, exact copy, assets, sizes, states and interaction targets. Supply an image when required. Apply the project's role rules and any authorized `project-orchestrator` assignment. Where independent review is mandatory, the author cannot self-approve.
- The main agent reviews feasibility and direction before implementation. Obtain any required user approval, and revisit material deviations. Continue only within the authorized implementation scope.
- The main agent owns in-app browser control and final runtime acceptance. Discover the permitted browser or editor tools for this session and reuse the correct live target. If unavailable, report the missing check without silently switching browsers.

## Compare stable visual states

- Use available before, concept and implementation views. Preserve evidence in the project's designated location when requested or required. Identify missing baselines instead of reconstructing a supposed before view.
- Compare the same screen and state at the same viewport dimensions and device pixel ratio. Wait for fonts and assets to load, and capture animations at a consistent frame or stable point. Record any remaining differences in state.
- Inspect layout, text, font rendering, spacing, color, image quality, clipping, layering, and interaction states. Check the requested behavior in the appropriate running environment; a static image cannot establish interaction behavior.
- Pixel differences are signals for locating regressions and areas to inspect. They do not decide whether a design is aesthetically acceptable, and a regression check does not replace the main agent's design approval or runtime acceptance.

## Optional pixel comparison

When image comparison helps, resolve this `SKILL.md` to its physical file path, following links or junctions, then locate `../../tools/visual_compare.py` from the skill directory. Do not resolve the tool from the current working directory or assume the skill is installed in this repository. Confirm the helper and its Pillow dependency are available before use.

```powershell
$tool = '<resolved-absolute-path-to-visual_compare.py>'
$before = 'C:\path\before.png' # Replace with existing image paths.
$after = 'C:\path\after.png'
$tag = [guid]::NewGuid().ToString('N')
$evidence = '<existing-project-approved-evidence-directory>'
$diff = Join-Path $evidence "visual-diff-$tag.png"
$report = Join-Path $evidence "visual-diff-$tag.json"
python -B $tool $before $after --threshold 12 --tile-size 64 --diff-output $diff --output $report
```

The tool accepts single-frame images of at most 10,000,000 pixels each with equal dimensions after EXIF orientation. It compares premultiplied-alpha channels and counts a change only above `--threshold` (0–255). A zero count at a positive threshold can hide small differences. Even threshold zero cannot prove byte identity. Use new PNG and JSON paths.

Review the generated diff image and the JSON change count, ratio, bounding box, and coarse regions against the actual screen. The report's `human_acceptance` is not assessed; do not present its metrics as design approval or as proof that layout, font, interaction, or runtime behavior is correct.
