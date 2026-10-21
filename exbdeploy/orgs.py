# -*- coding: utf-8 -*-
"""Session plumbing: arcpy stub, environment detection, and dual-org sign-in.

Generalises the single-org helper in examples/stadt-zuerich/_gis.py to named profiles, so a dev and a
prod connection can be held at the same time. Credentials never live in the
repo: they come from a stored ArcGIS profile. A plain-text env file is only used
when an org explicitly names one in deploy_map.json, as a one-time fallback that
re-seeds the profile.

Hosted ArcGIS Online Notebooks have no persistent profile store -- the container
home is discarded between runs -- so there you pass GIS objects in directly
instead (see exb_notebook.py).
"""
import sys

sys.modules.setdefault("arcpy", None)

from pathlib import Path  # noqa: E402  (stubs arcpy first)

from arcgis.gis import GIS  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent  # the project root


class DeployError(SystemExit):
    """A refused run.

    Subclasses SystemExit so the CLI still prints the message and exits 1,
    while a notebook can catch it as an ordinary exception.
    """


def die(msg):
    raise DeployError(f"ERROR: {msg}")


def can_prompt():
    """True when input() will actually reach a person.

    A notebook kernel is not a tty but does accept input(), so isatty() alone
    would refuse to prompt in Jupyter, ArcGIS Pro notebooks and hosted AGOL
    notebooks alike.
    """
    try:
        if sys.stdin is not None and sys.stdin.isatty():
            return True
    except Exception:
        pass
    try:
        from IPython import get_ipython
        return get_ipython() is not None
    except Exception:
        return False


def use_utf8_stdout():
    """Force UTF-8 on a console that needs it, and leave notebooks alone.

    A Jupyter stdout is already UTF-8 and has no .buffer to re-wrap, so the
    console fix from build_app.py must not run there.
    """
    if (getattr(sys.stdout, "encoding", "") or "").lower().startswith("utf"):
        return
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        import io
        sys.stdout = io.TextIOWrapper(buffer, encoding="utf-8")


def connect(profile, url=None, env_file=None):
    """Return a signed-in GIS for `profile`.

    Tries the stored profile first. If that is missing or stale and the org
    names an env file, falls back to the user/password in it and re-seeds the
    profile so the next run needs no file.
    """
    if not profile:
        die("deploy_map.json: every org needs a 'profile'")
    try:
        gis = GIS(profile=profile)
        if gis.users.me is not None:
            return gis
    except Exception:
        pass

    hint = (
        f"  seed it once in a Python shell:\n"
        f"    from arcgis.gis import GIS\n"
        f"    GIS({url or '<portal url>'!r}, '<user>', '<pwd>', profile={profile!r})"
    )
    if not env_file:
        die(f"profile {profile!r} is not usable.\n{hint}")

    env = Path(env_file)
    if not env.is_absolute():
        env = (ROOT / env).resolve()
    if not env.exists():
        die(f"profile {profile!r} is not usable and {env} does not exist.\n{hint}")
    if not url:
        die(f"org using env file {env} also needs a 'url' in deploy_map.json")

    user, pwd = env.read_text(encoding="utf-8").split()[:2]
    return GIS(url, user, pwd, profile=profile)


def connect_pair(cfg):
    """Sign in to both orgs described by a deploy_map dict. Returns (dev, prod)."""
    pair = []
    for side in ("dev", "prod"):
        org = cfg.get(side) or {}
        gis = connect(org.get("profile"), org.get("url"), org.get("env_file"))
        # keep the map honest: record the portal url we actually reached
        org["url"] = gis.url
        pair.append(gis)
    return tuple(pair)
