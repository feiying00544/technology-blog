#!/usr/bin/env python3
"""Compare two still images without modifying them or claiming visual acceptance."""

import argparse
from collections import deque
import json
from pathlib import Path
import sys
import warnings


MAX_PIXELS = 10_000_000


class ComparisonError(Exception):
    pass


def load_image(path, Image, ImageOps):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as original:
                if getattr(original, "n_frames", 1) != 1:
                    raise ComparisonError("Animated or multi-frame images are not supported")
                if original.width * original.height > MAX_PIXELS:
                    raise ComparisonError("Image exceeds the pixel limit")
                return ImageOps.exif_transpose(original).convert("RGBA")
    except ComparisonError:
        raise
    except (OSError, ValueError, Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
        raise ComparisonError("Image could not be read safely") from exc


def regions(mask, tile_size):
    width, height = mask.size
    occupied = set()
    for y in range(0, height, tile_size):
        for x in range(0, width, tile_size):
            if mask.crop((x, y, min(x + tile_size, width), min(y + tile_size, height))).getbbox():
                occupied.add((x // tile_size, y // tile_size))
    components = []
    while occupied:
        first = occupied.pop()
        queue = deque([first])
        cells = [first]
        while queue:
            x, y = queue.popleft()
            for neighbor in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if neighbor in occupied:
                    occupied.remove(neighbor)
                    queue.append(neighbor)
                    cells.append(neighbor)
        bounds_list = []
        count = 0
        for cell_x, cell_y in cells:
            left, top = cell_x * tile_size, cell_y * tile_size
            crop = mask.crop((left, top, min(left + tile_size, width), min(top + tile_size, height)))
            bounds = crop.getbbox()
            bounds_list.append((bounds[0] + left, bounds[1] + top, bounds[2] + left, bounds[3] + top))
            count += crop.histogram()[255]
        components.append({"bbox": [min(b[0] for b in bounds_list), min(b[1] for b in bounds_list),
                                    max(b[2] for b in bounds_list), max(b[3] for b in bounds_list)],
                           "changed_pixels": count})
    components.sort(key=lambda item: (-item["changed_pixels"], item["bbox"]))
    return components[:100], len(components) > 100


def compare(before, after, threshold, tile_size):
    try:
        from PIL import Image, ImageChops, ImageOps
    except ImportError as exc:
        raise ComparisonError("Pillow is required; use an environment where Pillow is installed") from exc
    first = load_image(before, Image, ImageOps)
    second = load_image(after, Image, ImageOps)
    if first.size != second.size:
        raise ComparisonError("Image dimensions differ after orientation; recapture at the same viewport")
    difference = ImageChops.difference(first.convert("RGBa"), second.convert("RGBa"))
    channels = difference.split()
    lookup = [255 if value > threshold else 0 for value in range(256)]
    mask = channels[0].point(lookup)
    for channel in channels[1:]:
        mask = ImageChops.lighter(mask, channel.point(lookup))
    total = first.width * first.height
    changed = mask.histogram()[255]
    boxes, truncated = regions(mask, tile_size) if changed else ([], False)
    return ({"schema_version": 1, "type": "visual_comparison",
             "status": "difference_detected" if changed else "no_difference_above_threshold",
             "width": first.width, "height": first.height, "threshold": threshold,
             "comparison": "premultiplied_rgba", "orientation": "exif_normalized",
             "total_pixels": total, "changed_pixels": changed, "changed_percent": round(changed * 100 / total, 6),
             "max_channel_difference": max(channel.getextrema()[1] for channel in channels),
             "max_alpha_difference": channels[3].getextrema()[1],
             "bbox": list(mask.getbbox()) if changed else None, "regions": boxes,
             "regions_truncated": truncated, "human_acceptance": "not_assessed"}, mask)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", help="Original image")
    parser.add_argument("after", help="Image to compare")
    parser.add_argument("--threshold", type=int, default=0, help="Per-channel change threshold (0..255)")
    parser.add_argument("--tile-size", type=int, default=64, help="Change region tile size (8..1024)")
    parser.add_argument("--diff-output", help="Create a new transparent red PNG change mask")
    parser.add_argument("--output", help="Create a new UTF-8 JSON report")
    args = parser.parse_args(argv)
    try:
        if not 0 <= args.threshold <= 255 or not 8 <= args.tile_size <= 1024:
            raise ComparisonError("Threshold must be 0..255 and tile size 8..1024")
        if args.diff_output and Path(args.diff_output).suffix.lower() != ".png":
            raise ComparisonError("Difference output must use the .png extension")
        destinations = [Path(p).resolve() for p in (args.diff_output, args.output) if p]
        if len(set(destinations)) != len(destinations):
            raise ComparisonError("Output paths must be different")
        if any(p.exists() or p.is_symlink() for p in destinations):
            raise ComparisonError("Output already exists; choose a new path")
        result, mask = compare(args.before, args.after, args.threshold, args.tile_size)
        if args.diff_output:
            from PIL import Image
            overlay = Image.new("RGBA", mask.size, (255, 0, 0, 0))
            overlay.putalpha(mask)
            with Path(args.diff_output).open("xb") as out:
                overlay.save(out, format="PNG")
        payload = (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8")
        if args.output:
            with Path(args.output).open("xb") as out:
                out.write(payload)
    except (ComparisonError, OSError, ValueError) as exc:
        result = {"schema_version": 1, "type": "error", "status": "error",
                  "error": str(exc) if isinstance(exc, ComparisonError) else "Comparison or output failed",
                  "human_acceptance": "not_assessed"}
        sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
        return 2
    sys.stdout.buffer.write(payload)
    return 1 if result["changed_pixels"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
