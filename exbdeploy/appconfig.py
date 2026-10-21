# -*- coding: utf-8 -*-
"""Read, re-point, validate and write an Experience Builder config.

A Web Experience keeps its config in two places, and they must stay consistent:

    draft      item RESOURCE  config/config.json   <- the Builder reads this
    published  item DATA      item.get_data()      <- the live app reads this

Writing only one of them is the classic failure: Esri KB 000033170 describes an
app that still runs but refuses to open in the Builder. write_config() below
mirrors WebExperience.save() (expbuilder.py:535-579) so both halves move
together, without the two extra resource downloads its constructor performs.

This module imports nothing from arcgis -- it works on Item objects handed in
by the caller.
"""
import json
import os
import re
import tempfile
import time
from pathlib import Path

CONFIG_RESOURCE = "config/config.json"


def _norm(s):
    return re.sub("[^A-Za-z0-9]+", "", s or "").lower()


# ------------------------------------------------------------------ utilities
def text_replace(text, replacements):
    """Replace every occurrence of each key with its value, longest key first.

    Same idea as the cloner's _text_replace (arcgis/_impl/common/_utils.py:207);
    kept local so we do not depend on a private helper. Longest-first ordering
    stops a short key from eating part of a longer one.
    """
    keys = sorted((k for k in replacements if k), key=len, reverse=True)
    if not keys:
        return text
    pattern = re.compile("|".join(map(re.escape, keys)))
    return pattern.sub(lambda m: replacements[m.group(0)], text)


def iter_datasources(cfg):
    """Every data source dict in the config, including nested children.

    Nested sources live under childDataSourceJsons and carry their own itemId,
    url and portalUrl -- WebExperience.datasources only exposes the top level.
    """
    def walk(node):
        if not isinstance(node, dict):
            return
        yield node
        for child in (node.get("childDataSourceJsons") or {}).values():
            yield from walk(child)

    for ds in (cfg.get("dataSources") or {}).values():
        yield from walk(ds)


def item_refs(cfg):
    """{item id: [source labels]} for every item referenced by a data source."""
    out = {}
    for ds in iter_datasources(cfg):
        iid = ds.get("itemId")
        if iid:
            out.setdefault(iid, []).append(ds.get("id") or ds.get("sourceLabel") or "?")
    return out


def referenced_ds_ids(cfg):
    """Every data source id referenced anywhere in the config."""
    found = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("dataSourceId", "mainDataSourceId", "rootDataSourceId") \
                        and isinstance(v, str):
                    found.add(v)
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(cfg)
    return found


def widgets_using(cfg, needle):
    """Widget ids whose config mentions `needle`."""
    return [wid for wid, w in (cfg.get("widgets") or {}).items()
            if needle in json.dumps(w, ensure_ascii=False)]


def webmap_layer_ids(item):
    """The internal operationalLayer/table ids of a web map item."""
    data = item.get_data() or {}
    ids = set()

    def walk(layers):
        for lyr in layers or []:
            if isinstance(lyr, dict):
                if "id" in lyr:
                    ids.add(str(lyr["id"]))
                walk(lyr.get("layers"))

    walk(data.get("operationalLayers"))
    walk(data.get("tables"))
    return ids


# ----------------------------------------------------------------------- read
def read_draft(item):
    return item.resources.get(CONFIG_RESOURCE)


def read_published(item):
    data = item.get_data()
    return data if isinstance(data, dict) else {}


# -------------------------------------------------------------------- rewrite
def rewrite(cfg, dev_gis, prod_gis, pairs, drop_children=False):
    """Re-point a dev config at prod. Returns (new_cfg, replacements_used).

    Mirrors the cloner's _clone_dict (_impl/common/_itemdef/_expbuilder.py:119):
    fix attributes.portalUrl, fix each data source's portalUrl/url, then do one
    whole-document text replace so ids buried in widget configs and nested
    childDataSourceJsons are caught too.

    `pairs` maps a dev item id to the already-existing prod Item.
    """
    new = json.loads(json.dumps(cfg, ensure_ascii=False))
    new.setdefault("attributes", {})["portalUrl"] = prod_gis.url

    if drop_children:
        for ds in (new.get("dataSources") or {}).values():
            ds.pop("childDataSourceJsons", None)

    for ds in iter_datasources(new):
        if "portalUrl" in ds:
            ds["portalUrl"] = prod_gis.url
        target = pairs.get(ds.get("itemId"))
        if target is not None and "url" in ds and target.url:
            ds["url"] = target.url

    replacements = {}
    for dev_id, target in pairs.items():
        if dev_id != target.id:
            replacements[dev_id] = target.id
        src = dev_gis.content.get(dev_id)
        # feature service urls embed the org key, so swap them explicitly
        if src is not None and src.url and target.url and src.url != target.url:
            replacements[src.url] = target.url
    if dev_gis.url != prod_gis.url:
        replacements[dev_gis.url] = prod_gis.url

    blob = text_replace(json.dumps(new, ensure_ascii=False), replacements)
    return json.loads(blob), replacements


# ------------------------------------------------------------------- validate
def check_structure(cfg):
    """Dangling widget / layout / page / data source references.

    Generalised from check() in examples/stadt-zuerich/build_app.py:669 -- no hardcoded widget ids and
    no exbVersion assertion, since the version travels with the release.
    """
    problems = []
    W = cfg.get("widgets") or {}
    L = cfg.get("layouts") or {}
    DS = cfg.get("dataSources") or {}

    for lid, lay in L.items():
        for slot in lay.get("order") or []:
            c = (lay.get("content") or {}).get(slot)
            if c is None:
                problems.append(f"{lid}: slot {slot} in order but not in content")
                continue
            wid = c.get("widgetId")
            if wid and wid not in W:
                problems.append(f"{lid}/{slot}: widget {wid} missing")

    for wid, w in W.items():
        for u in w.get("useDataSources") or []:
            root = u.get("rootDataSourceId") or u.get("dataSourceId") or ""
            if root.split("-")[0] not in DS:
                problems.append(f"{wid}: unknown data source {u.get('dataSourceId')}")
        for slot, bps in (w.get("layouts") or {}).items():
            for bp, lid in bps.items():
                if lid not in L:
                    problems.append(f"{wid}.{slot}.{bp}: layout {lid} missing")
        for mid in w.get("useMapWidgetIds") or []:
            if mid not in W:
                problems.append(f"{wid}: map widget {mid} missing")
        for ref in w.get("widgets") or []:
            if isinstance(ref, str) and ref not in W:
                problems.append(f"{wid}: lists missing widget {ref}")

    for pid, page in (cfg.get("pages") or {}).items():
        for bp, lid in (page.get("layout") or {}).items():
            if lid not in L:
                problems.append(f"page {pid}.{bp}: layout {lid} missing")

    return problems


def validate(cfg, dev_gis, prod_gis, pairs, replacements, prod_item=None):
    """Check a rewritten config before it is written. Returns (problems, warnings).

    Only transfer faults block the write -- a reference that did not survive the
    rewrite, a prod item that is missing or of the wrong type, a web map layer id
    the app binds to but the prod web map does not have. Those are the states
    that produce a silently broken app.

    Structural quirks inside the config itself only warn. They are identical in
    dev, where the release was already verified by hand, so refusing to ship them
    would mean the prod app can never catch up with a dev app that carries a
    harmless oddity. Pass strict mode at the call site to treat them as blocking.
    """
    problems = []
    warnings = [f"dev config: {p}" for p in check_structure(cfg)]
    blob = json.dumps(cfg, ensure_ascii=False)

    # 1. nothing from the dev org may survive the rewrite
    for stale in replacements:
        if stale in blob:
            problems.append(f"dev reference {stale} still present after rewrite")
    if dev_gis.url != prod_gis.url and dev_gis.url in blob:
        problems.append(f"dev org url {dev_gis.url} still present after rewrite")

    # 2. every data source must resolve in prod, with a matching type
    dev_types = {}
    for dev_id, target in pairs.items():
        src = dev_gis.content.get(dev_id)
        if src is not None:
            dev_types[target.id] = src.type
    for iid, labels in item_refs(cfg).items():
        where = ", ".join(sorted(set(labels)))
        target = prod_gis.content.get(iid)
        if target is None:
            problems.append(f"{where}: prod item {iid} not found or not readable")
            continue
        want = dev_types.get(iid)
        if want and _norm(target.type) != _norm(want):
            problems.append(
                f"{where}: prod item {iid} is {target.type}, dev item was {want}")

    # 3. web map layer ids: the suffix of dataSource_N-<layerid> must exist in
    #    the prod web map, or every widget bound to it loses its data silently
    refs = referenced_ds_ids(cfg)
    for ds_id, ds in (cfg.get("dataSources") or {}).items():
        if ds.get("type") != "WEB_MAP" or not ds.get("itemId"):
            continue
        wm = prod_gis.content.get(ds["itemId"])
        if wm is None:
            continue  # already reported above
        have = webmap_layer_ids(wm)
        prefix = ds_id + "-"
        for ref in sorted(r for r in refs if r.startswith(prefix)):
            suffix = ref[len(prefix):]
            if suffix in have or any(suffix.startswith(lid + "-") for lid in have):
                continue
            users = ", ".join(widgets_using(cfg, ref)) or "(no widget)"
            problems.append(
                f"prod web map {wm.title!r} has no layer {suffix} "
                f"(referenced as {ref} by {users})")

    # 4. ExB version drift between the incoming release and what prod runs
    incoming = cfg.get("exbVersion")
    if prod_item is not None:
        try:
            current = (read_draft(prod_item) or {}).get("exbVersion")
        except Exception:
            current = None
        if current and incoming and current != incoming:
            warnings.append(
                f"exbVersion {incoming} incoming vs {current} currently on prod")
        for kw in prod_item.typeKeywords or []:
            if kw.startswith(("version:", "publishVersion:")):
                ver = kw.split(":", 1)[1].strip()
                if incoming and ver and ver != incoming:
                    warnings.append(f"prod typeKeyword {kw!r} vs exbVersion {incoming}")

    return problems, warnings


# ------------------------------------------------------------------ resources
def plan_resources(dev_item, prod_item, skip=(CONFIG_RESOURCE,)):
    """(actions, extras): what to copy dev->prod, and what only prod has."""
    dev_res = [r["resource"] for r in dev_item.resources.list()]
    prod_res = {r["resource"] for r in prod_item.resources.list()}
    actions = [("update" if p in prod_res else "add", p)
               for p in dev_res if p not in skip]
    extras = sorted(prod_res - set(dev_res) - set(skip))
    return actions, extras


def copy_resources(dev_item, prod_item, actions, tmp_dir):
    """Download each planned resource from dev and add/update it on prod."""
    done = []
    for verb, path in actions:
        folder, _, name = path.rpartition("/")
        dest = Path(tmp_dir) / (folder or "_root")
        dest.mkdir(parents=True, exist_ok=True)
        local = dev_item.resources.get(path, try_json=False,
                                       out_folder=str(dest), out_file_name=name)
        kw = {"file": str(local), "file_name": name}
        if folder:
            kw["folder_name"] = folder
        getattr(prod_item.resources, verb)(**kw)
        done.append((verb, path))
    return done


# ---------------------------------------------------------------------- write
def write_config(item, gis, cfg, publish=False):
    """Write the draft resource, and on publish the item data and url too.

    Mirrors WebExperience.save() exactly, including its typeKeyword handling:
    a published item drops to "status: Changed" on a draft-only save, while an
    item that was never published stays "status: Draft".
    """
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                     encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False)
        tmp = fh.name
    try:
        item.resources.update(folder_name="config", file_name="config.json", file=tmp)
    finally:
        os.unlink(tmp)

    keywords = list(item.typeKeywords or [])
    for i, kw in enumerate(keywords):
        if kw == "status: Published":
            keywords[i] = "status: Changed"

    if not publish:
        return item.update(item_properties={"typeKeywords": keywords})

    for i, kw in enumerate(keywords):
        if "status" in kw:
            keywords[i] = "status: Published"
    props = {"typeKeywords": keywords}
    if getattr(gis, "_is_agol", False):
        props["url"] = f"https://experience.arcgis.com/experience/{item.itemid}"
    else:
        props["url"] = f"{gis.url}/apps/experiencebuilder/experience/?id={item.itemid}"
    return item.update(item_properties=props, data=cfg)


# --------------------------------------------------------------------- backup
def backup(item, out_dir, stamp=None):
    """Snapshot an item's resources and published data. No server-side undo exists."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    zip_name = f"backup_prod_{stamp}.zip"
    item.resources.export(save_path=str(out), file_name=zip_name)
    meta = {
        "itemId": item.id,
        "title": item.title,
        "type": item.type,
        "typeKeywords": list(item.typeKeywords or []),
        "url": item.url,
        "saved": stamp,
        "data": read_published(item),
    }
    meta_path = out / f"backup_prod_{stamp}_data.json"
    meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False),
                         encoding="utf-8")
    return out / zip_name, meta_path
