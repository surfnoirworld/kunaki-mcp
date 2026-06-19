#!/usr/bin/env python3
"""
Kunaki Artwork Prep Tool

Validates and auto-resizes artwork files to meet Kunaki's exact specifications.
Always outputs JPG at 300 DPI.

Usage:
    pip install Pillow
    python kunaki_prep_artwork.py --config path/to/product.json --output path/to/output_dir/
    python kunaki_prep_artwork.py --check path/to/product.json
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

try:
    from PIL import Image
    import PIL.ImageFile
    PIL.ImageFile.LOAD_TRUNCATED_IMAGES = True
except ImportError:
    print("ERROR: Pillow not installed. Run: pip install Pillow")
    sys.exit(1)


# ─── Specs ────────────────────────────────────────────────────────────────────

ARTWORK_SPECS = {
    "cd_jewel": {
        "disc":  (1394, 1394),
        "front": (1423, 1411),
        "back":  (1423, 1411),
        "tray":  (1772, 1385),
    },
    "cd_jacket": {
        "disc":  (1394, 1394),
        "cover": (3000, 1500),
    },
    "cd_dvdcase": {
        "disc":   (1394, 1394),
        "cover":  (3236, 2173),
        "insert": (1500, 2175),
    },
    # Verified against live ProductSubmissionVinyl2023.asp (recon 2026-06-18):
    # front + back jacket (3675²) and Side A/B record labels (1200²).
    "vinyl_12_black": {
        "front":  (3675, 3675),
        "back":   (3675, 3675),
        "disc_a": (1200, 1200),
        "disc_b": (1200, 1200),
    },
    "vinyl_12_picture": {
        "cover":     (3675, 3675),
        "picture_a": (3540, 3540),
        "picture_b": (3540, 3540),
    },
    "vinyl_7": {
        "cover":   (2185, 2185),
        "label_a": (992, 992),
        "label_b": (992, 992),
    },
    "cassette": {
        "label":  (1050, 496),
        "j_card": (1200, 1110),
    },
}


def get_spec_key(cfg: dict) -> str:
    pt = cfg.get("product_type", "cd")
    case = cfg.get("case_type", "jewel").lower().replace(" ", "_")
    vtype = cfg.get("vinyl_type", "12_black").lower()

    if pt == "cd":
        return f"cd_{case}"
    elif pt == "vinyl":
        return f"vinyl_{vtype}"
    elif pt == "cassette":
        return "cassette"
    return "cd_jewel"


def check_artwork(cfg: dict) -> list[dict]:
    """Check artwork files and return a report."""
    spec_key = get_spec_key(cfg)
    specs = ARTWORK_SPECS.get(spec_key, {})
    artwork = cfg.get("artwork", {})
    report = []

    for key, (target_w, target_h) in specs.items():
        path = artwork.get(key)
        if not path:
            report.append({
                "key": key,
                "status": "MISSING",
                "message": f"No file specified for '{key}'",
                "required_size": f"{target_w}×{target_h}",
                "path": None,
            })
            continue

        p = Path(path)
        if not p.exists():
            report.append({
                "key": key,
                "status": "NOT_FOUND",
                "message": f"File not found: {path}",
                "required_size": f"{target_w}×{target_h}",
                "path": path,
            })
            continue

        try:
            img = Image.open(p)
            w, h = img.size
            mode = img.mode

            if w == target_w and h == target_h:
                status = "OK"
                message = f"✓ {w}×{h} — perfect"
            else:
                status = "RESIZE_NEEDED"
                message = f"⚠ {w}×{h} → needs {target_w}×{target_h} (will resize)"

            report.append({
                "key": key,
                "status": status,
                "message": message,
                "actual_size": f"{w}×{h}",
                "required_size": f"{target_w}×{target_h}",
                "mode": mode,
                "format": img.format,
                "path": path,
            })
        except Exception as e:
            report.append({
                "key": key,
                "status": "ERROR",
                "message": f"Could not open image: {e}",
                "required_size": f"{target_w}×{target_h}",
                "path": path,
            })

    return report


def prep_artwork(cfg: dict, output_dir: Path, resize: bool = True) -> dict:
    """
    Process artwork files — validate, resize if needed, convert to JPG.
    Returns dict of {key: output_path}.
    """
    spec_key = get_spec_key(cfg)
    specs = ARTWORK_SPECS.get(spec_key, {})
    artwork = cfg.get("artwork", {})
    output_dir.mkdir(parents=True, exist_ok=True)

    result = {}

    for key, (target_w, target_h) in specs.items():
        path = artwork.get(key)
        if not path or not Path(path).exists():
            print(f"  [SKIP] {key}: not found")
            continue

        p = Path(path)
        out_path = output_dir / f"{key}_{target_w}x{target_h}.jpg"

        try:
            img = Image.open(p)
            w, h = img.size

            # Convert to RGB (required for JPG)
            if img.mode in ("RGBA", "P", "LA"):
                background = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                background.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")

            # Resize if needed
            if (w, h) != (target_w, target_h):
                if resize:
                    print(f"  [RESIZE] {key}: {w}×{h} → {target_w}×{target_h}")
                    img = img.resize((target_w, target_h), Image.LANCZOS)
                else:
                    print(f"  [WARN] {key}: {w}×{h} ≠ {target_w}×{target_h} (not resizing)")

            # Save as JPG at 300 DPI
            img.save(out_path, "JPEG", quality=95, dpi=(300, 300))
            print(f"  ✓ {key}: saved to {out_path.name}")
            result[key] = str(out_path)

        except Exception as e:
            print(f"  [ERROR] {key}: {e}")

    return result


def main():
    parser = argparse.ArgumentParser(
        description="Validate and resize Kunaki artwork to exact spec",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Check artwork without modifying files:
  python kunaki_prep_artwork.py --check ~/music/yhtbt/cd_jewel.json

  # Resize and output to a new directory:
  python kunaki_prep_artwork.py --config ~/music/yhtbt/cd_jewel.json --output ~/music/yhtbt/prepped/

  # Resize in-place (overwrites originals):
  python kunaki_prep_artwork.py --config ~/music/yhtbt/cd_jewel.json --output ~/music/yhtbt/artwork/
        """
    )
    parser.add_argument("--config", help="Product config JSON path")
    parser.add_argument("--check", help="Check artwork sizes without modifying (alias for --config with check-only)")
    parser.add_argument("--output", default="./prepped_artwork", help="Output directory for processed files")
    parser.add_argument("--no-resize", action="store_true", help="Report issues without resizing")

    args = parser.parse_args()

    config_path = args.config or args.check
    if not config_path:
        parser.print_help()
        sys.exit(1)

    with open(config_path) as f:
        cfg = json.load(f)

    base = Path(config_path).parent

    # Expand relative paths
    artwork = cfg.get("artwork", {})
    for k, v in artwork.items():
        if v and not Path(v).is_absolute():
            cfg["artwork"][k] = str(base / v)

    spec_key = get_spec_key(cfg)
    print(f"Product type: {cfg.get('product_type')} / Spec key: {spec_key}")
    print(f"Title: {cfg.get('title', '(untitled)')}\n")

    # Check mode
    if args.check:
        report = check_artwork(cfg)
        print("Artwork check:\n")
        all_ok = True
        for item in report:
            icon = "✓" if item["status"] == "OK" else ("⚠" if "RESIZE" in item["status"] else "✗")
            print(f"  {icon} {item['key']:12s}  {item['message']}")
            if item["status"] not in ("OK", "RESIZE_NEEDED"):
                all_ok = False
        if all_ok:
            print("\n✓ All artwork files found (some may need resizing)")
        else:
            print("\n✗ Some files are missing or unreadable")
        return

    # Prep mode
    output_dir = Path(args.output)
    print(f"Output directory: {output_dir}\n")

    result = prep_artwork(cfg, output_dir, resize=not args.no_resize)

    print(f"\n✓ Processed {len(result)} artwork file(s) to: {output_dir}")
    print("\nTo use these in your product config, update artwork paths to:")
    for key, path in result.items():
        print(f"  \"{key}\": \"{path}\"")


if __name__ == "__main__":
    main()
