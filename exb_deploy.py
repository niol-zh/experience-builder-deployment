# -*- coding: utf-8 -*-
"""Release an Experience Builder app from the dev org into the existing prod item.

clone_items cannot be reused for a second release: it always creates a new item
with a new URL. This pushes the dev config into the prod experience that already
exists, so its item id -- and the app URL people have bookmarked -- never change.

    python exb_deploy.py status
    python exb_deploy.py init-map
    python exb_deploy.py sync-schema                 # report
    python exb_deploy.py sync-schema --apply
    python exb_deploy.py deploy-app --dry-run
    python exb_deploy.py deploy-app                  # draft only
    python exb_deploy.py deploy-app --publish        # go live
    python exb_deploy.py restore --from backups/backup_prod_<ts>.zip

Run the schema sync before the app: ExB widget configs cache field lists, so
prod needs the new fields in place before the new app config lands.
"""
import argparse
import json
import sys
import tempfile
import zipfile
from pathlib import Path

import _exbcfg as exbcfg  # noqa: E402
import _itemmap as imap  # noqa: E402
import _schema as schema  # noqa: E402
from _orgs import (DeployError, can_prompt, connect,  # noqa: E402  (stubs arcpy)
                   connect_pair, die, use_utf8_stdout)

use_utf8_stdout()

HERE = Path(__file__).resolve().parent
BACKUPS = HERE / "backups"
BUILDER = "https://experience.arcgis.com/builder/?id={}"
LIVE = "https://experience.arcgis.com/experience/{}"

__all__ = ["DeployError", "cmd_status", "cmd_init_map", "cmd_clone_once",
           "cmd_deploy_app", "cmd_sync_schema", "cmd_restore"]


def _sign_in(args, cfg):
    """Use GIS objects handed in by a caller, else sign in from the map file.

    Hosted AGOL notebooks have no profile store, so exb_notebook passes live
    GIS objects through args instead.
    """
    dev = getattr(args, "dev_gis", None)
    prod = getattr(args, "prod_gis", None)
    if dev is not None and prod is not None:
        for side, gis in (("dev", dev), ("prod", prod)):
            cfg.setdefault(side, {})["url"] = gis.url
        return dev, prod
    return connect_pair(cfg)


def _experience_items(cfg, dev_gis, prod_gis):
    exp = cfg.get("experience") or {}
    if not exp.get("dev") or not exp.get("prod"):
        die("deploy_map.json needs experience.dev and experience.prod item ids")
    dev_item = dev_gis.content.get(exp["dev"])
    prod_item = prod_gis.content.get(exp["prod"])
    if dev_item is None:
        die(f"dev experience {exp['dev']} not found in {dev_gis.url}")
    if prod_item is None:
        die(f"prod experience {exp['prod']} not found in {prod_gis.url}")
    for label, item in (("dev", dev_item), ("prod", prod_item)):
        if item.type != "Web Experience":
            die(f"{label} item {item.id} is a {item.type}, not a Web Experience")
    return dev_item, prod_item


def _confirm(question, skip):
    if skip:
        return True
    if not can_prompt():
        die(f"{question} -- no terminal to confirm on; re-run with --yes")
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


# --------------------------------------------------------------------- status
def cmd_status(args):
    cfg = imap.load(args.map)
    dev_gis, prod_gis = _sign_in(args, cfg)
    print(f"dev   {dev_gis.url}  as {dev_gis.users.me.username}")
    print(f"prod  {prod_gis.url}  as {prod_gis.users.me.username}")

    for side, gis in (("dev", dev_gis), ("prod", prod_gis)):
        iid = (cfg.get("experience") or {}).get(side)
        print(f"\n{side} experience")
        if not iid:
            print("  !! not set in deploy_map.json")
            continue
        item = gis.content.get(iid)
        if item is None:
            print(f"  !! {iid} not found or not readable")
            continue
        status = next((k for k in item.typeKeywords or [] if k.startswith("status:")),
                      "status: ?")
        print(f"  title       {item.title}")
        print(f"  item        {item.id}")
        print(f"  url         {item.url}")
        print(f"  {status}")
        try:
            draft = exbcfg.read_draft(item) or {}
        except Exception as exc:
            print(f"  !! draft resource {exbcfg.CONFIG_RESOURCE} unreadable: {exc}")
            continue
        data = exbcfg.read_published(item)
        print(f"  exbVersion  {draft.get('exbVersion')}")
        if data.get("__not_publish") or (not data and "Draft" in status):
            print("  published   never published -- draft only")
        elif not data:
            # published/changed but no data: the Esri KB 000033170 broken state
            print(f"  published   !! {status} but the item has no data")
        elif draft.get("timestamp") == data.get("timestamp"):
            print("  published   in sync with the draft")
        else:
            print(f"  published   DIVERGED -- draft {draft.get('timestamp')} "
                  f"vs published {data.get('timestamp')} (unpublished changes)")

    print("\nmapping")
    items = cfg.get("items") or {}
    if not items:
        print("  !! empty -- run: python exb_deploy.py init-map")
    for dev_id, entry in sorted(items.items(), key=lambda kv: str(kv[1])):
        pid = imap.prod_id(cfg, dev_id)
        title = entry.get("title", "?") if isinstance(entry, dict) else "?"
        kind = entry.get("type", "?") if isinstance(entry, dict) else "?"
        if not pid:
            print(f"  !! {dev_id}  {title}  -> unmapped")
            continue
        target = prod_gis.content.get(pid)
        if target is None:
            print(f"  !! {dev_id}  {title}  -> {pid} missing in prod")
        elif imap._norm(target.type) != imap._norm(kind):
            print(f"  !! {dev_id}  {title}  -> {pid} is {target.type}, expected {kind}")
        else:
            print(f"  ok {dev_id}  {title}  ({kind})  -> {pid}")
    return 0


# ------------------------------------------------------------------ init-map
def _services_in_webmap(item):
    """{item id: title} for every service referenced by a web map."""
    data = item.get_data() or {}
    found = {}

    def walk(layers):
        for lyr in layers or []:
            if not isinstance(lyr, dict):
                continue
            if lyr.get("itemId"):
                found[lyr["itemId"]] = lyr.get("title") or ""
            walk(lyr.get("layers"))

    walk(data.get("operationalLayers"))
    walk(data.get("tables"))
    return found


def cmd_init_map(args):
    path = Path(args.map) if args.map else imap.MAP_PATH
    if not path.exists():
        template = json.loads(json.dumps(imap.TEMPLATE))
        app_id = HERE / "app_item_id.txt"
        if app_id.exists():
            template["experience"]["dev"] = app_id.read_text(encoding="utf-8").strip()
        path.write_text(json.dumps(template, indent=2, ensure_ascii=False),
                        encoding="utf-8")
        print(f"wrote template {path}")
        if template["experience"]["dev"]:
            print(f"  experience.dev taken from app_item_id.txt: "
                  f"{template['experience']['dev']}")
        todo = ["prod.profile", "prod.url", "experience.prod"]
        if not template["experience"]["dev"]:
            todo.insert(0, "experience.dev")
        print(f"  fill in {', '.join(todo)},")
        print("  then run init-map again to map the data sources")
        return 0

    cfg = imap.load(path)
    dev_gis, prod_gis = _sign_in(args, cfg)

    exp = cfg.setdefault("experience", {})
    if not exp.get("dev"):
        die("deploy_map.json needs experience.dev -- the dev Web Experience item id")
    dev_item = dev_gis.content.get(exp["dev"])
    if dev_item is None:
        die(f"dev experience {exp['dev']} not found in {dev_gis.url}")
    if dev_item.type != "Web Experience":
        die(f"dev item {dev_item.id} is a {dev_item.type}, not a Web Experience")

    # the prod counterpart is usually findable by title, so it need not be
    # filled in by hand before the first run
    if not exp.get("prod"):
        print("experience.prod is empty")
        picked = imap.pick(prod_gis, dev_item, "experience")
        if picked is None:
            die("no prod experience chosen -- clone the app across once, "
                "then run init-map again")
        exp["prod"] = picked.id
        imap.save(cfg, path)
        print(f"  experience.prod set to {picked.id}")

    draft = exbcfg.read_draft(dev_item) or {}
    refs = exbcfg.item_refs(draft)
    print(f"dev experience references {len(refs)} item(s)")

    webmaps = []
    for dev_id in sorted(refs):
        target = imap.resolve(cfg, dev_gis, prod_gis, dev_id, interactive=True,
                              what="data source")
        if target is not None and target.type == "Web Map":
            webmaps.append((dev_id, target))

    # the feature services behind each web map, so sync-schema has pairs
    for dev_wm_id, _prod_wm in webmaps:
        dev_wm = dev_gis.content.get(dev_wm_id)
        if dev_wm is None:
            continue
        services = _services_in_webmap(dev_wm)
        if services:
            print(f'\n  services behind "{dev_wm.title}": {len(services)}')
        for svc_id in sorted(services):
            imap.resolve(cfg, dev_gis, prod_gis, svc_id, interactive=True,
                         what="service")

    saved = imap.save(cfg, path)
    print(f"\nsaved {saved}")
    return 0


# ---------------------------------------------------------------- clone-once
def _source_id(item):
    """The dev item a cloned item came from; clone_items records it as a keyword."""
    for kw in item.typeKeywords or []:
        if kw.startswith("source-"):
            return kw[len("source-"):]
    return None


def cmd_clone_once(args):
    """The very first transfer. Every release after this one is deploy-app."""
    cfg = imap.load(args.map)
    dev_gis, prod_gis = _sign_in(args, cfg)

    exp = cfg.setdefault("experience", {})
    if not exp.get("dev"):
        die("deploy_map.json needs experience.dev -- the dev Web Experience item id")
    if exp.get("prod"):
        die(f"experience.prod is already set to {exp['prod']}.\n"
            f"  clone-once is only for the first transfer; use deploy-app from now on")
    dev_item = dev_gis.content.get(exp["dev"])
    if dev_item is None:
        die(f"dev experience {exp['dev']} not found in {dev_gis.url}")
    if dev_item.type != "Web Experience":
        die(f"dev item {dev_item.id} is a {dev_item.type}, not a Web Experience")

    print(f"dev   {dev_item.title}  ({dev_item.id})")
    print(f"prod  {prod_gis.url}  as {prod_gis.users.me.username}")

    draft = exbcfg.read_draft(dev_item) or {}
    refs = exbcfg.item_refs(draft)
    print(f"\n{len(refs)} item(s) referenced by the dev config")

    mapping, missing = {}, []
    for dev_id in sorted(refs):
        src = dev_gis.content.get(dev_id)
        label = src.title if src is not None else dev_id
        target = imap.resolve(cfg, dev_gis, prod_gis, dev_id, args.interactive,
                              what="data source")
        if target is None:
            missing.append((dev_id, label))
            print(f"  -  {label}  not in prod yet")
        else:
            mapping[dev_id] = target.id
            print(f"  ok {label}  ->  {target.id}")

    if missing and not args.copy_data:
        # the dangerous default is copying data into an org that already has it,
        # so an unmapped data source has to be an explicit decision
        print("\nno production counterpart for:")
        for dev_id, label in missing:
            print(f"  - {label}  ({dev_id})")
        die("map them first (init-map), or pass --copy-data to clone the data too")

    plan = "the experience"
    if args.copy_data and missing:
        plan += f" and {len(missing)} data item(s)"
    if mapping:
        plan += f", reusing {len(mapping)} existing prod item(s)"
    print(f"\nwill clone {plan}")
    if args.dry_run:
        # clone_items follows dependencies, so the real item count is larger
        # than the data sources named in the config -- spell it out
        print("\nexpected new items in prod:")
        print(f"  {dev_item.type:<16} {dev_item.title}")
        for dev_id, label in missing:
            src = dev_gis.content.get(dev_id)
            if src is None:
                print(f"  {'?':<16} {label}  (not readable in dev)")
                continue
            print(f"  {src.type:<16} {src.title}")
            if src.type == "Web Map":
                for svc_id in _services_in_webmap(src):
                    svc = dev_gis.content.get(svc_id)
                    if svc is not None:
                        print(f"    via web map: {svc.type:<16} {svc.title}")
        print("\ndry run -- nothing cloned")
        return 0
    if not _confirm(f"clone into {prod_gis.url}?", args.yes):
        print("aborted")
        return 1

    created = prod_gis.content.clone_items(
        items=[dev_item],
        item_mapping=mapping or None,
        copy_data=bool(args.copy_data),
        search_existing_items=False,
        folder=args.folder,
    ) or []
    print(f"\nclone_items created {len(created)} item(s)")

    new_exp = None
    for item in created:
        src_id = _source_id(item)
        print(f"  {item.type:<16} {item.title}   {item.id}")
        if item.type == "Web Experience" and (src_id == dev_item.id or new_exp is None):
            new_exp = item
        elif src_id:
            src = dev_gis.content.get(src_id)
            if src is not None:
                imap.remember(cfg, src_id, src, item)

    # data sources that were reused rather than cloned belong in the map too
    for dev_id, prod_id_ in mapping.items():
        src = dev_gis.content.get(dev_id)
        tgt = prod_gis.content.get(prod_id_)
        if src is not None and tgt is not None:
            imap.remember(cfg, dev_id, src, tgt)

    if new_exp is None:
        die("clone_items returned no Web Experience -- deploy_map.json left alone")
    exp["prod"] = new_exp.id
    saved = imap.save(cfg, args.map)

    print(f"\nexperience.prod = {new_exp.id}")
    print(f"items mapped     = {len(cfg.get('items') or {})}")
    print(f"saved            = {saved}")
    print(f"\nbuilder  {BUILDER.format(new_exp.id)}")
    print(f"live     {LIVE.format(new_exp.id)}")
    print("\nthis URL is now fixed. every further release goes through:")
    print("  python exb_deploy.py deploy-app --dry-run")
    return 0


# ---------------------------------------------------------------- deploy-app
def cmd_deploy_app(args):
    cfg = imap.load(args.map)
    dev_gis, prod_gis = _sign_in(args, cfg)
    dev_item, prod_item = _experience_items(cfg, dev_gis, prod_gis)
    print(f"dev   {dev_item.title}  ({dev_item.id})")
    print(f"prod  {prod_item.title}  ({prod_item.id})")

    print("\nreading dev draft ...")
    draft = exbcfg.read_draft(dev_item)
    if not draft:
        die(f"dev item has no {exbcfg.CONFIG_RESOURCE} resource")
    refs = exbcfg.item_refs(draft)
    print(f"  {len(refs)} referenced item(s), exbVersion {draft.get('exbVersion')}")

    pairs, unresolved = {}, []
    for dev_id in sorted(refs):
        target = imap.resolve(cfg, dev_gis, prod_gis, dev_id, args.interactive,
                              what="data source")
        if target is None:
            unresolved.append(dev_id)
        else:
            pairs[dev_id] = target
    if args.interactive and pairs:
        imap.save(cfg, args.map)
    if unresolved:
        print("\nunmapped data sources:")
        for dev_id in unresolved:
            print(f"  - {dev_id}  ({', '.join(refs[dev_id])})")
        die("add them to deploy_map.json, or re-run with --interactive")

    print("\nre-pointing config ...")
    new_cfg, repl = exbcfg.rewrite(draft, dev_gis, prod_gis, pairs,
                                   drop_children=args.drop_child_datasources)
    for dev_id, target in sorted(pairs.items()):
        print(f"  {dev_id} -> {target.id}  ({target.title})")
    if args.drop_child_datasources:
        print("  dropped childDataSourceJsons (ExB regenerates them)")

    print("\nvalidating ...")
    problems, warnings = exbcfg.validate(new_cfg, dev_gis, prod_gis, pairs, repl,
                                         prod_item)
    for warn in warnings:
        print(f"  warning: {warn}")
    if warnings and getattr(args, "strict", False):
        problems = problems + [f"(--strict) {w}" for w in warnings]
    elif warnings:
        print("  these also exist in the dev app; --strict would block on them")
    if problems:
        print("INTEGRITY PROBLEMS:")
        for p in problems:
            print("  -", p)
        die("nothing written")
    print("  integrity checks passed")

    res_actions, extras = [], []
    if not args.no_resources:
        res_actions, extras = exbcfg.plan_resources(dev_item, prod_item)
        print(f"\nresources: {len(res_actions)} to copy")
        for verb, path in res_actions:
            print(f"  {verb:<6} {path}")
        for path in extras:
            print(f"  keep   {path}   (only on prod)")

    if args.dry_run:
        out = HERE / "deploy_out.json"
        out.write_text(json.dumps(new_cfg, indent=1, ensure_ascii=False),
                       encoding="utf-8")
        print(f"\ndry run -- nothing written, no backup taken")
        print(f"  rewritten config -> {out}")
        return 0

    what = "draft AND published app" if args.publish else "draft only"
    if not _confirm(f"\nwrite {what} to prod item {prod_item.id}?", args.yes):
        print("aborted")
        return 1

    print("\nbacking up prod ...")
    try:
        zip_path, meta_path = exbcfg.backup(prod_item, BACKUPS)
    except Exception as exc:
        # ArcGIS Online has no revert, so an un-backed-up overwrite is one-way
        die(f"backup failed ({exc}) -- refusing to overwrite prod without one")
    print(f"  {zip_path}")
    print(f"  {meta_path}")

    if res_actions:
        print("copying resources ...")
        with tempfile.TemporaryDirectory() as tmp:
            for verb, path in exbcfg.copy_resources(dev_item, prod_item, res_actions, tmp):
                print(f"  {verb:<6} {path}")

    print("writing config ...")
    exbcfg.write_config(prod_item, prod_gis, new_cfg, publish=args.publish)
    print(f"\nbuilder  {BUILDER.format(prod_item.id)}")
    if args.publish:
        print(f"live     {LIVE.format(prod_item.id)}   (updated)")
    else:
        print(f"live     {LIVE.format(prod_item.id)}   (still the previous release)")
        print("  verify the draft in the builder, then: deploy-app --publish")
    return 0


# --------------------------------------------------------------- sync-schema
def _fmt_field(fld):
    bits = [fld.get("type", "?").replace("esriFieldType", "")]
    if fld.get("type") == "esriFieldTypeString" and fld.get("length"):
        bits[0] += f"({fld['length']})"
    dom = fld.get("domain") or {}
    if dom.get("name"):
        bits.append(f"domain:{dom['name']}")
    if fld.get("defaultValue") not in (None, ""):
        bits.append(f"default:{fld['defaultValue']}")
    return f"{fld.get('name', '?'):<28} {' '.join(bits)}"


def _report_layer(name, buckets):
    print(f'  layer "{name}"')
    for fld in buckets["fields_added"]:
        print(f"    + field  {_fmt_field(fld)}")
    for idx in buckets["indexes_added"]:
        print(f"    + index  {idx.get('name')}  ({idx.get('fields')})")
    for fld, changes in buckets["props_changed"]:
        for attr, old, new in changes:
            print(f"    ~ field  {fld['name']:<28} {attr}: {old!r} -> {new!r}")
    for fld in buckets["fields_removed"]:
        print(f"    - field  {fld['name']:<28} MANUAL -- deleting destroys the column")
    for fld, changes in buckets["hard_changed"]:
        for attr, old, new in changes:
            print(f"    ! field  {fld['name']:<28} {attr}: {old!r} -> {new!r}  "
                  f"MANUAL -- ArcGIS Online cannot change this; add a new field, "
                  f"calculate, drop the old one")


def cmd_sync_schema(args):
    cfg = imap.load(args.map)
    dev_gis, prod_gis = _sign_in(args, cfg)
    from arcgis.features import FeatureLayerCollection  # after the arcpy stub

    pairs = imap.pairs_of_type(cfg, "Feature Service")
    if args.item:
        pairs = [p for p in pairs if p[0] == args.item]
    if not pairs:
        die("no Feature Service pairs in deploy_map.json -- run init-map")

    todo = []  # (label, tgt_flc, tgt_item, per_layer, layers_added)
    for dev_id, prod_id_ in pairs:
        dev_item = dev_gis.content.get(dev_id)
        prod_item = prod_gis.content.get(prod_id_)
        if dev_item is None or prod_item is None:
            print(f"!! skipping {dev_id} -> {prod_id_}: item not readable")
            continue
        print(f"\n{dev_item.title}")
        print(f"  dev  {dev_id}   prod {prod_id_}")
        src_flc = FeatureLayerCollection.fromitem(dev_item)
        tgt_flc = FeatureLayerCollection.fromitem(prod_item)
        per_layer, added, removed = schema.diff_service(src_flc, tgt_flc)

        if args.layer:
            want = args.layer.lower()
            per_layer = {k: v for k, v in per_layer.items() if k == want}
            added = [l for l in added
                     if str(l.properties.get("name", "")).lower() == want]

        touched = False
        for name, (_src, _tgt, buckets) in sorted(per_layer.items()):
            if schema.is_empty(buckets):
                continue
            touched = True
            _report_layer(str(_src.properties.get("name") or name), buckets)
        for lyr in added:
            props = lyr.properties
            touched = True
            print(f'  + layer "{props.get("name")}"  ({props.get("type", "Feature Layer")}, '
                  f'{len(props.get("fields") or [])} fields)')
            print("      NOTE cross-org layer creation is the least-tested path here; "
                  "try it on a scratch service first")
        for lyr in removed:
            print(f'  - layer "{lyr.properties.get("name")}"  '
                  f"MANUAL -- only in prod, left alone")
        if not touched:
            print("  in sync")
        else:
            todo.append((dev_item.title, tgt_flc, prod_item, per_layer, added))

    if not todo:
        print("\nnothing to do")
        return 0
    if not args.apply:
        print("\nreport only -- re-run with --apply to add the additive changes")
        if not args.update_props:
            print("  (alias/domain/editable updates also need --update-props)")
        return 0

    if not _confirm("\napply the additive changes to prod?", args.yes):
        print("aborted")
        return 1

    print("\napplying ...")
    backfill_notes, view_notes = [], []
    for title, tgt_flc, prod_item, per_layer, added in todo:
        print(f"\n{title}")
        if added:
            res = schema.add_layers(tgt_flc, added)
            print(f"  + {len(added)} layer/table -> {res}")
        for name, (src_lyr, tgt_lyr, buckets) in sorted(per_layer.items()):
            label = str(src_lyr.properties.get("name") or name)
            if buckets["fields_added"]:
                res = schema.add_fields(tgt_lyr, buckets["fields_added"])
                print(f'  + {len(buckets["fields_added"])} field(s) on "{label}" -> {res}')
                backfill_notes += [(label, n, d) for n, d
                                   in schema.default_backfills(buckets["fields_added"])]
            if buckets["indexes_added"]:
                res = schema.add_indexes(tgt_lyr, buckets["indexes_added"])
                print(f'  + {len(buckets["indexes_added"])} index(es) on "{label}" -> {res}')
            if buckets["props_changed"] and args.update_props:
                res = schema.update_props(tgt_lyr, buckets["props_changed"])
                print(f'  ~ {len(buckets["props_changed"])} field prop(s) on "{label}" -> {res}')
            elif buckets["props_changed"]:
                print(f'  ~ {len(buckets["props_changed"])} field prop(s) on "{label}" '
                      f"skipped (needs --update-props)")
        for view in schema.dependent_views(prod_item):
            view_notes.append((title, view.title, view.id))

    print("\nafter this run:")
    print("  added fields are NULL on existing rows unless the default carried "
          "'WITH VALUES'")
    for label, name, default in backfill_notes:
        print(f"    {label}.{name}: default {default!r} will NOT reach existing rows")
    if view_notes:
        print("  hosted feature layer views do NOT inherit new fields -- update these:")
        for svc, vtitle, vid in view_notes:
            print(f"    {svc} -> view {vtitle}  ({vid})")
    return 0


# -------------------------------------------------------------------- restore
def cmd_restore(args):
    cfg = imap.load(args.map)
    prod_gis = getattr(args, "prod_gis", None)
    if prod_gis is None:
        org = cfg.get("prod") or {}
        prod_gis = connect(org.get("profile"), org.get("url"), org.get("env_file"))
    iid = (cfg.get("experience") or {}).get("prod")
    prod_item = prod_gis.content.get(iid)
    if prod_item is None:
        die(f"prod experience {iid} not found in {prod_gis.url}")

    zip_path = Path(args.src)
    if not zip_path.is_absolute():
        zip_path = (HERE / zip_path).resolve()
    if not zip_path.exists():
        die(f"no backup at {zip_path}")

    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        if exbcfg.CONFIG_RESOURCE not in names:
            die(f"{zip_path} has no {exbcfg.CONFIG_RESOURCE}")
        saved_cfg = json.loads(zf.read(exbcfg.CONFIG_RESOURCE).decode("utf-8"))
        print(f"restoring {zip_path.name} onto {prod_item.title} ({prod_item.id})")
        print(f"  exbVersion {saved_cfg.get('exbVersion')}, "
              f"timestamp {saved_cfg.get('timestamp')}")
        print(f"  {len(names)} resource(s) in the backup")
        what = "draft AND published app" if args.publish else "draft only"
        if not _confirm(f"  overwrite the {what}?", args.yes):
            print("aborted")
            return 1

        existing = {r["resource"] for r in prod_item.resources.list()}
        with tempfile.TemporaryDirectory() as tmp:
            zf.extractall(tmp)
            for path in names:
                if path == exbcfg.CONFIG_RESOURCE or path.endswith("/"):
                    continue
                folder, _, name = path.rpartition("/")
                kw = {"file": str(Path(tmp) / path), "file_name": name}
                if folder:
                    kw["folder_name"] = folder
                verb = "update" if path in existing else "add"
                getattr(prod_item.resources, verb)(**kw)
                print(f"  {verb:<6} {path}")

    exbcfg.write_config(prod_item, prod_gis, saved_cfg, publish=args.publish)
    print(f"\nbuilder  {BUILDER.format(prod_item.id)}")
    if args.publish:
        print(f"live     {LIVE.format(prod_item.id)}   (rolled back)")
    else:
        print(f"live     {LIVE.format(prod_item.id)}   (unchanged -- add --publish "
              f"to roll the live app back too)")
    return 0


# ------------------------------------------------------------------------ cli
def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--map", help="path to deploy_map.json")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="read-only health check of both orgs")
    sub.add_parser("init-map", help="create or extend deploy_map.json")

    clo = sub.add_parser("clone-once", help="first transfer only: clone into prod "
                                            "and record the ids")
    clo.add_argument("--copy-data", action="store_true",
                     help="also clone data sources that prod does not have yet")
    clo.add_argument("--interactive", action="store_true",
                     help="ask about data sources that are not mapped yet")
    clo.add_argument("--folder", help="prod folder for the new items")
    clo.add_argument("--dry-run", action="store_true",
                     help="show what would be cloned, change nothing")
    clo.add_argument("--yes", action="store_true", help="skip the confirmation")

    dep = sub.add_parser("deploy-app", help="push the dev release into the prod item")
    dep.add_argument("--publish", action="store_true",
                     help="also update the live app (default: draft only)")
    dep.add_argument("--dry-run", action="store_true",
                     help="validate and write deploy_out.json, change nothing")
    dep.add_argument("--interactive", action="store_true",
                     help="ask about unmapped data sources")
    dep.add_argument("--no-resources", action="store_true",
                     help="skip copying images and icons")
    dep.add_argument("--drop-child-datasources", action="store_true",
                     help="delete childDataSourceJsons instead of re-pointing them")
    dep.add_argument("--strict", action="store_true",
                     help="also block on structural quirks inherited from dev")
    dep.add_argument("--yes", action="store_true", help="skip the confirmation")

    syn = sub.add_parser("sync-schema", help="diff and additively sync feature services")
    syn.add_argument("--apply", action="store_true",
                     help="perform the additive changes (default: report only)")
    syn.add_argument("--update-props", action="store_true",
                     help="also apply alias/domain/editable changes")
    syn.add_argument("--item", help="limit to one dev feature service item id")
    syn.add_argument("--layer", help="limit to one layer name")
    syn.add_argument("--yes", action="store_true", help="skip the confirmation")

    res = sub.add_parser("restore", help="roll the prod experience back to a backup")
    res.add_argument("--from", dest="src", required=True, help="backup zip")
    res.add_argument("--publish", action="store_true",
                     help="also roll the live app back")
    res.add_argument("--yes", action="store_true", help="skip the confirmation")

    args = ap.parse_args()
    handlers = {
        "status": cmd_status,
        "init-map": cmd_init_map,
        "clone-once": cmd_clone_once,
        "deploy-app": cmd_deploy_app,
        "sync-schema": cmd_sync_schema,
        "restore": cmd_restore,
    }
    sys.exit(handlers[args.cmd](args) or 0)


if __name__ == "__main__":
    main()
