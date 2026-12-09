# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate edition assets from the original credited icon before packaging."""
from pathlib import Path
import shutil

from PIL import Image
from library.edition_branding import SOURCE_DIR, EDITION_DIR, recolor_icon


ICO_SIZES = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]


def prepare_icons(root):
    root = Path(root)
    source = root / SOURCE_DIR
    output = root / EDITION_DIR
    output.mkdir(parents=True, exist_ok=True)
    for path in source.iterdir():
        if path.suffix.lower() not in (".png", ".bmp"):
            continue
        with Image.open(path) as original:
            icon = recolor_icon(original)
            if path.suffix.lower() == ".bmp":
                icon = icon.convert("RGB")
            icon.save(output / path.name)
    with Image.open(source / "icon.ico") as original:
        sizes = original.ico.sizes()
        largest = max(sizes, key=lambda size: size[0] * size[1])
        icon = recolor_icon(original.ico.getimage(largest))
        if min(icon.size) < 256:
            icon = icon.resize((256, 256), Image.Resampling.LANCZOS)
        icon.save(output / "icon.ico", sizes=ICO_SIZES)
    with Image.open(output / "icon.ico") as generated:
        if not set(ICO_SIZES).issubset(generated.ico.sizes()):
            raise RuntimeError("Incomplete multi-resolution edition ICO")
    shutil.copyfile(source / "LICENSE", output / "LICENSE")
    author = (source / "AUTHOR.md").read_text(encoding="utf-8")
    (output / "AUTHOR.md").write_text(
        author + "\n\nAdaptation: lavender recolouring by Mugen Art Lab; original shape retained.\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    prepare_icons(Path(__file__).resolve().parents[1])
