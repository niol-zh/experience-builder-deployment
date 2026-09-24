# -*- coding: utf-8 -*-
"""Diff two hosted feature services across orgs, and apply the additive delta.

Everything goes through FeatureLayer.manager / FeatureLayerCollection.manager,
which derive the /rest/admin/ url themselves and inject the token from their own
GIS connection (managers.py:3834). Two GIS objects, no manual token handling --
the REST token dance is only needed when calling the endpoint by hand.

What ArcGIS Online can and cannot do to a hosted layer's schema:

    add a field / index / layer   addToDefinition       additive, keeps data
    alias, domain, editable       updateDefinition      safe, opt-in here
    delete a field                deleteFromDefinition  destroys the column
    change type / length / rename not possible          rebuild the field

So this module only ever calls addToDefinition on its own, offers
updateDefinition behind a flag, and reports the rest as manual work.
"""
import json
import re

# Fields every hosted layer carries that must never be copied between orgs.
BASE_SYSTEM_FIELDS = {
    "objectid", "globalid", "shape", "shape__area", "shape__length",
    "creationdate", "creator", "editdate", "editor",
}

# Field properties that updateDefinition can change on an existing field.
PROP_ATTRS = ("alias", "domain", "editable", "defaultValue")

# Field properties that cannot be changed at all once the field exists.
HARD_ATTRS = ("type", "length", "nullable")

# Keys worth carrying into an addToDefinition field payload. sqlType is left
# out on purpose: Esri's own examples omit it and the service assigns it.
FIELD_KEYS = ("name", "type", "alias", "nullable", "editable", "length",
              "defaultValue", "domain", "visible", "description")

INDEX_KEYS = ("name", "fields", "isUnique", "isAscending", "description",
              "indexType")

# Service/org specific keys that must be stripped from a layer definition
# before it is posted into a different org.
LAYER_STRIP = (
    "serviceItemId", "adminLayerInfo", "sourceServiceName", "url", "id",
    "currentVersion", "syncCapabilities", "changeTrackingInfo", "editFieldsInfo",
    "isDataVersioned", "parentLayer", "subLayers", "relationships",
    "indexes", "sourceSpatialReference",
)


def _props(obj):
    """A plain, JSON-safe dict from a PropertyMap.

    dict() on a PropertyMap hands back the raw mapping, so nested values are
    already plain JSON types. The default= hook mirrors PropertyMap.__repr__
    for the occasional pydantic model that turns up in newer service JSON.
    """
    def _fallback(o):
        if hasattr(o, "model_dump"):
            return o.model_dump(exclude_none=True, by_alias=True)
        return str(o)

    return json.loads(json.dumps(dict(obj.properties), default=_fallback))


def system_fields(props):
    """System and editor-tracking field names for one layer, lowercased."""
    names = set(BASE_SYSTEM_FIELDS)
    for key in ("objectIdField", "globalIdField"):
        val = props.get(key)
        if val:
            names.add(val.lower())
    for val in (props.get("editFieldsInfo") or {}).values():
        if isinstance(val, str):
            names.add(val.lower())
    for fld in props.get("fields") or []:
        if fld.get("type") in ("esriFieldTypeOID", "esriFieldTypeGlobalID",
                               "esriFieldTypeGeometry"):
            names.add((fld.get("name") or "").lower())
    return names


def collect_layers(flc):
    """{lowercased layer name: layer} across both layers and tables."""
    out = {}
    for lyr in list(flc.layers) + list(flc.tables):
        name = str(lyr.properties.get("name") or "")
        if name:
            out[name.lower()] = lyr
    return out


# ---------------------------------------------------------------------- diff
def diff_layer(src_lyr, tgt_lyr):
    """Compare one layer pair. Returns a dict of change buckets."""
    src, tgt = _props(src_lyr), _props(tgt_lyr)
    skip = system_fields(src) | system_fields(tgt)

    s_fields = {f["name"].lower(): f for f in src.get("fields") or []}
    t_fields = {f["name"].lower(): f for f in tgt.get("fields") or []}

    added, removed, props_changed, hard_changed = [], [], [], []
    for key, fld in s_fields.items():
        if key in skip:
            continue
        if key not in t_fields:
            added.append(fld)
            continue
        other = t_fields[key]
        hard = []
        for attr in HARD_ATTRS:
            if attr == "length" and fld.get("type") != "esriFieldTypeString":
                continue
            if attr in fld and fld.get(attr) != other.get(attr):
                hard.append((attr, other.get(attr), fld.get(attr)))
        if hard:
            hard_changed.append((fld, hard))
            continue
        soft = [(a, other.get(a), fld.get(a))
                for a in PROP_ATTRS if fld.get(a) != other.get(a)]
        if soft:
            props_changed.append((fld, soft))

    for key, fld in t_fields.items():
        if key not in skip and key not in s_fields:
            removed.append(fld)

    s_idx = {i["name"].lower(): i for i in src.get("indexes") or []}
    t_idx = {i["name"].lower(): i for i in tgt.get("indexes") or []}
    idx_added = [i for k, i in s_idx.items()
                 if k not in t_idx and not _covers_system(i, skip)]

    return {
        "fields_added": added,
        "fields_removed": removed,
        "props_changed": props_changed,
        "hard_changed": hard_changed,
        "indexes_added": idx_added,
    }


def _covers_system(index, skip):
    """True if an index is only over system fields (AGOL manages those itself)."""
    parts = [p.strip().lower() for p in str(index.get("fields") or "").split(",")]
    return bool(parts) and all(p in skip for p in parts if p)


def diff_service(src_flc, tgt_flc):
    """Compare a whole service pair, matching layers by name.

    Layer ids are not comparable across orgs, so name is the only stable key.
    Returns (per_layer, layers_added, layers_removed).
    """
    src_layers = collect_layers(src_flc)
    tgt_layers = collect_layers(tgt_flc)

    per_layer = {}
    for name, src_lyr in src_layers.items():
        if name in tgt_layers:
            per_layer[name] = (src_lyr, tgt_layers[name], diff_layer(src_lyr, tgt_layers[name]))

    layers_added = [src_layers[n] for n in src_layers if n not in tgt_layers]
    layers_removed = [tgt_layers[n] for n in tgt_layers if n not in src_layers]
    return per_layer, layers_added, layers_removed


def is_empty(buckets):
    return not any(buckets.values())


# ------------------------------------------------------------------ payloads
def field_payload(fld):
    """An addToDefinition field entry built from a source field definition."""
    out = {k: fld[k] for k in FIELD_KEYS if k in fld and fld[k] is not None}
    out.setdefault("nullable", True)
    out.setdefault("editable", True)
    if out.get("type") != "esriFieldTypeString":
        out.pop("length", None)
    return out


def index_payload(index):
    return {k: index[k] for k in INDEX_KEYS if k in index and index[k] is not None}


def prop_payload(fld, changes):
    """An updateDefinition entry carrying only the properties that differ."""
    out = {"name": fld["name"]}
    for attr, _old, new in changes:
        out[attr] = new
    return out


def layer_payload(lyr):
    """A layer definition stripped of everything specific to the source org.

    Cross-org layer creation is the least-travelled path here -- Esri documents
    addToDefinition with a database tableName that means nothing in another org.
    Try it on a scratch service before trusting it in production.
    """
    props = _props(lyr)
    out = {k: v for k, v in props.items() if k not in LAYER_STRIP}
    skip = system_fields(props)
    out["fields"] = [
        field_payload(f) for f in props.get("fields") or []
        if (f.get("name") or "").lower() not in skip
    ]
    return out


# --------------------------------------------------------------------- apply
def add_fields(tgt_lyr, fields):
    payload = {"fields": [field_payload(f) for f in fields]}
    return tgt_lyr.manager.add_to_definition(payload, future=True).result()


def add_indexes(tgt_lyr, indexes):
    payload = {"indexes": [index_payload(i) for i in indexes]}
    return tgt_lyr.manager.add_to_definition(payload, future=True).result()


def update_props(tgt_lyr, changed):
    payload = {"fields": [prop_payload(f, ch) for f, ch in changed]}
    return tgt_lyr.manager.update_definition(payload, future=True).result()


def add_layers(tgt_flc, layers):
    """Add whole layers/tables at service level, split by geometry presence."""
    results = []
    new_layers = [layer_payload(l) for l in layers
                  if _props(l).get("type") != "Table"]
    new_tables = [layer_payload(l) for l in layers
                  if _props(l).get("type") == "Table"]
    if new_layers:
        results.append(tgt_flc.manager.add_to_definition(
            {"layers": new_layers}, future=True).result())
    if new_tables:
        results.append(tgt_flc.manager.add_to_definition(
            {"tables": new_tables}, future=True).result())
    return results


# ------------------------------------------------------------------ reporting
def default_backfills(fields):
    """Added fields whose defaultValue will NOT reach existing rows.

    Esri back-fills existing records only when the default carries the
    "WITH VALUES" suffix, e.g. "'A' WITH VALUES". Without it the column is NULL
    for every row that already exists.
    """
    out = []
    for fld in fields:
        dv = fld.get("defaultValue")
        if dv not in (None, "") and not re.search(r"WITH\s+VALUES\s*$", str(dv), re.I):
            out.append((fld["name"], dv))
    return out


def dependent_views(service_item):
    """Hosted feature layer views built on a service. New fields do not reach them.

    A view is linked to its source by Service2Service; Service2Data is the
    relationship to the file a service was published from, so both are tried.
    """
    views, seen = [], set()
    for rel in ("Service2Service", "Service2Data"):
        try:
            related = service_item.related_items(rel, "forward") or []
        except Exception:
            continue
        for item in related:
            if "View Service" in (item.typeKeywords or []) and item.id not in seen:
                seen.add(item.id)
                views.append(item)
    return views
