# -*- coding: utf-8 -*-
"""deploy_map.json -- the dev <-> prod item mapping, and the prompts that fill it.

An entry may be written either as a bare prod item id (handy when editing the
file by hand) or as {"prod": ..., "title": ..., "type": ...}, which is what the
tool writes back so the file stays readable.
"""
import json
import re
from pathlib import Path

from .orgs import can_prompt, die

ROOT = Path(__file__).resolve().parent.parent
MAP_PATH = ROOT / "deploy_map.json"


def default_map_path():
    """deploy_map.json in the working directory, else next to the package."""
    local = Path.cwd() / "deploy_map.json"
    return local if local.exists() else MAP_PATH

TEMPLATE = {
    "dev": {"profile": "esrich", "url": "https://esrich.maps.arcgis.com"},
    "prod": {"profile": "", "url": ""},
    "experience": {"dev": "", "prod": ""},
    "items": {},
}


def _norm(s):
    return re.sub("[^A-Za-z0-9]+", "", s or "").lower()


# ----------------------------------------------------------------- file access
def load(path=None):
    p = Path(path) if path else default_map_path()
    if not p.exists():
        die(f"no mapping file at {p}\n  run:  python exb_deploy.py init-map")
    cfg = json.loads(p.read_text(encoding="utf-8"))
    cfg["_path"] = str(p)
    return cfg


def save(cfg, path=None):
    p = Path(path or cfg.get("_path") or default_map_path())
    out = {k: v for k, v in cfg.items() if not k.startswith("_")}
    p.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


# -------------------------------------------------------------------- lookups
def prod_id(cfg, dev_id):
    """The mapped prod item id for a dev item id, or None."""
    entry = (cfg.get("items") or {}).get(dev_id)
    if isinstance(entry, dict):
        return entry.get("prod") or None
    return entry or None


def remember(cfg, dev_id, dev_item, prod_item):
    cfg.setdefault("items", {})[dev_id] = {
        "prod": prod_item.id,
        "title": (dev_item or prod_item).title,
        "type": prod_item.type,
    }


def pairs_of_type(cfg, wanted):
    """[(dev_id, prod_id)] for every mapped entry whose cached type matches."""
    out = []
    for dev_id, entry in (cfg.get("items") or {}).items():
        if not isinstance(entry, dict) or not entry.get("prod"):
            continue
        if _norm(entry.get("type")) == _norm(wanted):
            out.append((dev_id, entry["prod"]))
    return out


def suggest(prod_gis, dev_item, limit=8):
    """Prod items with the same type, exact title matches first."""
    want = _norm(dev_item.type)
    try:
        hits = prod_gis.content.search(query=f'title:"{dev_item.title}"', max_items=50)
    except Exception:
        hits = []
    scored = [(it.title != dev_item.title, it) for it in hits if _norm(it.type) == want]
    scored.sort(key=lambda t: t[0])
    return [it for _, it in scored[:limit]]


# --------------------------------------------------------------- interactive
def resolve(cfg, dev_gis, prod_gis, dev_id, interactive=False, what="item"):
    """The prod Item mapped to dev_id, prompting when allowed. None if unresolved.

    A mapping that points at a missing item, or at one whose type no longer
    matches the dev item, is treated as unresolved and re-asked.
    """
    dev_item = dev_gis.content.get(dev_id)
    mapped = prod_id(cfg, dev_id)
    if mapped:
        it = prod_gis.content.get(mapped)
        if it is None:
            print(f"  !! {what} {dev_id}: mapped prod item {mapped} no longer exists")
        elif dev_item is not None and _norm(it.type) != _norm(dev_item.type):
            print(f"  !! {what} {dev_id}: prod item {mapped} is {it.type}, "
                  f"dev item is {dev_item.type}")
        else:
            return it

    if not interactive:
        return None
    if not can_prompt():
        print(f"  !! {what} {dev_id} unmapped and nothing to prompt on")
        return None
    if dev_item is None:
        print(f"  !! {what} {dev_id} not readable in the dev org; cannot suggest")
        return None

    picked = pick(prod_gis, dev_item, what)
    if picked is not None:
        remember(cfg, dev_id, dev_item, picked)
    return picked


def pick(prod_gis, dev_item, what="item"):
    """Offer prod candidates for a dev item and let the user choose one.

    Returns the chosen prod Item, or None if skipped. Used both for the mapped
    data sources and for the prod experience itself, which is why it is
    separate from resolve() and its deploy_map bookkeeping.
    """
    if not can_prompt():
        print(f"  !! no terminal to ask about the {what} on")
        return None

    print(f'\n  looking for the prod {what}: "{dev_item.title}"  ({dev_item.type})')
    cands = suggest(prod_gis, dev_item)
    for i, it in enumerate(cands, 1):
        star = " *" if it.title == dev_item.title else "  "
        print(f"   {i}){star} {it.title}   {it.type}   {it.id}")
    if not cands:
        print("    (no prod item found with that title and type)")

    while True:
        raw = input("    pick a number, paste a prod item id, or Enter to skip: ").strip()
        if not raw:
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(cands):
            picked = cands[int(raw) - 1]
        else:
            picked = prod_gis.content.get(raw)
            if picked is None:
                print(f"    no item {raw} in the prod org, try again")
                continue
        if _norm(picked.type) != _norm(dev_item.type):
            print(f"    {picked.id} is {picked.type}, dev item is {dev_item.type}; "
                  f"refusing a type mismatch")
            continue
        print(f'    -> "{picked.title}"  {picked.id}')
        return picked
