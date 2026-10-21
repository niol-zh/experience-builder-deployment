# -*- coding: utf-8 -*-
"""Upload the Stadt Zürich wordmark into the app's image resources.

Two variants: the original Züriblau logo (light backgrounds, splash) and a white
one for the Züriblau header bar. Also writes images/image-resources-list.json,
the bookkeeping index the builder expects.
"""
import io
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from _gis import connect  # noqa: E402

HERE = Path(__file__).resolve().parent
ITEM_ID = (HERE / "app_item_id.txt").read_text().strip()
LOGO_URL = "https://www.stadt-zuerich.ch/content/dam/corporate-design/de/logos/stadt-zuerich.svg"

BLUE = ("widget_19", "stadt-zuerich.svg", "stadtzuerichlogoblau")
WHITE = ("widget_2", "stadt-zuerich-weiss.svg", "stadtzuerichlogo")


def main():
    svg = urllib.request.urlopen(LOGO_URL).read().decode("utf-8")
    # strip the XMP metadata block: large and irrelevant
    svg = re.sub(r"<metadata>.*?</metadata>", "", svg, flags=re.S)
    assert "#0F05A0" in svg, "expected Züriblau fill in the logo"
    white = svg.replace("fill:#0F05A0", "fill:#FFFFFF")

    tmp = HERE / "_logo_tmp"
    tmp.mkdir(exist_ok=True)
    (tmp / BLUE[1]).write_text(svg, encoding="utf-8")
    (tmp / WHITE[1]).write_text(white, encoding="utf-8")

    gis = connect()
    item = gis.content.get(ITEM_ID)
    existing = {r["resource"] for r in item.resources.list()}

    index = {}
    ts = int(time.time() * 1000)
    for folder, fname, origin_id in (BLUE, WHITE):
        path = f"images/{folder}/{fname}"
        f = str(tmp / fname)
        if path in existing:
            item.resources.update(file=f, folder_name=f"images/{folder}", file_name=fname)
            print("updated", path)
        else:
            item.resources.add(file=f, folder_name=f"images/{folder}", file_name=fname)
            print("added  ", path)
        index[origin_id] = {
            "originalName": fname, "fileName": fname,
            "size": (tmp / fname).stat().st_size,
            "url": "${appResourceUrl}/" + path,
            "created": ts, "resourcesPrefix": f"images/{folder}",
            "referedIds": [], "originId": origin_id,
            "fileFormat": "image/svg+xml", "isUseCompress": False,
            "originalWidth": 250, "originalHeight": 82,
        }

    idx_file = tmp / "image-resources-list.json"
    idx_file.write_text(json.dumps(index), encoding="utf-8")
    if "images/image-resources-list.json" in existing:
        item.resources.update(file=str(idx_file), folder_name="images",
                              file_name="image-resources-list.json")
    else:
        item.resources.add(file=str(idx_file), folder_name="images",
                           file_name="image-resources-list.json")
    print("resource index written")
    for r in item.resources.list():
        print("  ", r["resource"], r.get("size"))


if __name__ == "__main__":
    main()
