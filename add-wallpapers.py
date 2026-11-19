#!/usr/bin/env python3
"""Add your own pictures to Pi Calendar's wallpaper picker.

    python3 add-wallpapers.py "Group name" picture1.jpg picture2.png ...
    python3 add-wallpapers.py "Group name" some/folder/

Each picture is shrunk to 4K at most, saved as a JPEG in photos/ with a small
thumbnail, and listed under "Group name" in photos/index.local.json. The group
gets its own row (and its own Shuffle button) in Theme and wallpaper.

Your pictures and index.local.json are ignored by git, so they never end up in
a public copy. Copy them to the server afterwards (see README.md, "Adding your
own wallpapers"). Running it again with the same group replaces that group.

Needs Pillow: sudo apt install python3-pil  (or: pip install pillow)
"""
import json
import re
import sys
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:
    sys.exit("This needs Pillow: sudo apt install python3-pil  (or: pip install pillow)")

PHOTOS = Path(__file__).resolve().parent / "photos"
INDEX = PHOTOS / "index.local.json"
KINDS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
LONGEST = 3840            # 4K wide; bigger only makes the app slower
THUMB = 480


def pictures(paths):
    for path in map(Path, paths):
        if path.is_dir():
            yield from sorted(p for p in path.iterdir() if p.suffix.lower() in KINDS)
        elif path.suffix.lower() in KINDS:
            yield path
        else:
            print(f"Skipped {path}: not a picture")


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    group, files = sys.argv[1].strip(), list(pictures(sys.argv[2:]))
    if not group or not files:
        sys.exit("Give a group name and at least one picture.")
    # File names: "my-chemical-romance-1.jpg" from "My Chemical Romance"
    slug = re.sub(r"[^a-z0-9]+", "-", group.lower()).strip("-") or "pictures"
    index = json.loads(INDEX.read_text()) if INDEX.exists() else []
    for old in [p for p in index if p["group"] == group]:
        for name in (f"{old['id']}.jpg", f"{old['id']}.t.jpg"):
            (PHOTOS / name).unlink(missing_ok=True)
    index = [p for p in index if p["group"] != group]

    for n, path in enumerate(files, 1):
        with Image.open(path) as picture:
            picture = ImageOps.exif_transpose(picture).convert("RGB")
            picture.thumbnail((LONGEST, LONGEST), Image.LANCZOS)
            pid = f"{slug}-{n}"
            picture.save(PHOTOS / f"{pid}.jpg", quality=86, optimize=True, progressive=True)
            picture.thumbnail((THUMB, THUMB), Image.LANCZOS)
            picture.save(PHOTOS / f"{pid}.t.jpg", quality=80)
        index.append({"id": pid, "group": group, "name": f"{group} {n}"})
        print(f"Added {path.name} as {pid}.jpg")
    INDEX.write_text(json.dumps(index, indent=1) + "\n")
    print(f"\n{len(files)} pictures in \"{group}\". Now copy photos/{slug}-* and "
          f"photos/index.local.json to the server.")


if __name__ == "__main__":
    main()
