"""Shared sign-in helper: stubs arcpy (no Pro license in this shell), then connects."""
import sys
sys.modules.setdefault("arcpy", None)

from pathlib import Path
from arcgis.gis import GIS

ENV = Path(__file__).resolve().parent.parent / "env.txt"
PORTAL = "https://esrich.maps.arcgis.com"


def connect():
    try:
        gis = GIS(profile="esrich")
        if gis.users.me is not None:
            return gis
    except Exception:
        pass
    user, pwd = ENV.read_text().split()[:2]
    return GIS(PORTAL, user, pwd, profile="esrich")


if __name__ == "__main__":
    g = connect()
    print("signed in as", g.users.me.username)
