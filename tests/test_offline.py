# -*- coding: utf-8 -*-
"""Offline tests for the re-pointing, validation and schema-diff logic.

Both orgs are stubbed, so nothing here touches ArcGIS Online and no credentials
are needed. Run it from anywhere:

    python tests/test_offline.py
"""
import io
import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from exbdeploy import appconfig as exbcfg  # noqa: E402
from exbdeploy import schema  # noqa: E402

DEV_URL = "https://devorg.maps.arcgis.com"
PROD_URL = "https://prodorg.maps.arcgis.com"
DEV_WM = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
PROD_WM = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

fails = []


def ok(label, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}{'  ' + detail if detail else ''}")
    if not cond:
        fails.append(label)


# --------------------------------------------------------------------- stubs
class FakeItem:
    def __init__(self, iid, title, itype, url=None, data=None, keywords=None):
        self.id = self.itemid = iid
        self.title, self.type, self.url = title, itype, url
        self._data = data or {}
        self.typeKeywords = keywords or []

    def get_data(self, try_json=True):
        return self._data


class FakeGIS:
    def __init__(self, url, items):
        self.url = url
        self._items = {i.id: i for i in items}
        self.content = self
        self._is_agol = True

    def get(self, iid):
        return self._items.get(iid)


def load_config():
    path = ROOT / "tests" / "fixtures" / "sample_config.json"
    return json.loads(path.read_text(encoding="utf-8"))


def rewrite_against(prod_wm_data):
    """Re-point the fixture config at a prod org whose web map holds given layers."""
    dev = FakeGIS(DEV_URL, [FakeItem(DEV_WM, "Demo Map", "Web Map")])
    prod = FakeGIS(PROD_URL, [FakeItem(PROD_WM, "Demo Map", "Web Map",
                                       data=prod_wm_data)])
    pairs = {DEV_WM: prod.get(PROD_WM)}
    cfg, repl = exbcfg.rewrite(load_config(), dev, prod, pairs)
    problems, warnings = exbcfg.validate(cfg, dev, prod, pairs, repl)
    return cfg, problems, warnings


# ------------------------------------------------------------------ helpers
print("== text_replace: longest key wins ==")
got = exbcfg.text_replace("abc abcdef", {"abc": "X", "abcdef": "Y"})
ok("longest-first", got == "X Y", repr(got))

print("\n== iter_datasources reaches nested children ==")
nested = {"dataSources": {"ds1": {"id": "ds1", "itemId": "A",
                                  "childDataSourceJsons": {
                                      "7": {"id": "ds1-7", "itemId": "B"}}}}}
seen = {d.get("itemId") for d in exbcfg.iter_datasources(nested)}
ok("finds parent and child", seen == {"A", "B"}, str(seen))

print("\n== structure check on the untouched fixture ==")
base = exbcfg.check_structure(load_config())
ok("fixture is internally consistent", not base, "; ".join(base[:3]))

broken = load_config()
broken["widgets"]["widget_3"] = {"id": "widget_3", "uri": "widgets/common/controller/",
                                 "widgets": ["widget_9"]}
ok("dangling controller entry is reported",
   any("widget_9" in p for p in exbcfg.check_structure(broken)))

# --------------------------------------------------------------- re-pointing
GOOD_WM = {"operationalLayers": [{"id": "17ab-layer-3", "title": "Layer 3"}]}
BAD_WM = {"operationalLayers": [{"id": "9999-layer-0", "title": "rebuilt"}]}

print("\n== rewrite against a CLONED prod web map (layer ids match) ==")
cfg, problems, warnings = rewrite_against(GOOD_WM)
blob = json.dumps(cfg, ensure_ascii=False)
ok("attributes.portalUrl re-pointed", cfg["attributes"]["portalUrl"] == PROD_URL)
ok("dataSource portalUrl re-pointed",
   cfg["dataSources"]["dataSource_1"]["portalUrl"] == PROD_URL)
ok("dataSource itemId re-pointed",
   cfg["dataSources"]["dataSource_1"]["itemId"] == PROD_WM)
ok("no dev item id survives", DEV_WM not in blob)
ok("no dev org url survives", DEV_URL not in blob)
ok("validation is clean", not problems, "; ".join(problems[:3]))
ok("widget count unchanged", len(cfg["widgets"]) == len(load_config()["widgets"]))
ok("source config untouched", load_config()["attributes"]["portalUrl"] == DEV_URL)

print("\n== rewrite against a HAND-BUILT prod web map (layer ids differ) ==")
_cfg, problems2, _w = rewrite_against(BAD_WM)
missing = [p for p in problems2 if "has no layer" in p]
ok("missing layer id is caught", len(missing) == 1, f"{len(missing)} reported")
ok("the report names the widget", missing and "widget_2" in missing[0],
   missing[0][:90] if missing else "")

print("\n== validate catches a wrong-type prod item ==")
dev = FakeGIS(DEV_URL, [FakeItem(DEV_WM, "Demo Map", "Web Map")])
prod = FakeGIS(PROD_URL, [FakeItem(PROD_WM, "Demo Map", "Feature Service", data={})])
pairs = {DEV_WM: prod.get(PROD_WM)}
cfg_w, repl_w = exbcfg.rewrite(load_config(), dev, prod, pairs)
prob_w, _ = exbcfg.validate(cfg_w, dev, prod, pairs, repl_w)
ok("type mismatch reported", any("is Feature Service" in p for p in prob_w),
   "; ".join(p for p in prob_w if "Feature Service" in p)[:90])

print("\n== structural quirks warn, they do not block ==")
dev = FakeGIS(DEV_URL, [FakeItem(DEV_WM, "Demo Map", "Web Map")])
prod = FakeGIS(PROD_URL, [FakeItem(PROD_WM, "Demo Map", "Web Map", data=GOOD_WM)])
pairs = {DEV_WM: prod.get(PROD_WM)}
cfg_b, repl_b = exbcfg.rewrite(broken, dev, prod, pairs)
prob_b, warn_b = exbcfg.validate(cfg_b, dev, prod, pairs, repl_b)
ok("dangling widget does not block", not prob_b, "; ".join(prob_b[:2]))
ok("dangling widget warns", any("widget_9" in w for w in warn_b))

# -------------------------------------------------------------- schema diff
print("\n== schema diff ==")


class FakeLayer:
    def __init__(self, props):
        self.properties = props


def lyr(name, fields, indexes=(), ltype="Feature Layer"):
    return FakeLayer({"name": name, "type": ltype, "objectIdField": "OBJECTID",
                      "fields": list(fields), "indexes": list(indexes),
                      "editFieldsInfo": {"creationDateField": "CreationDate",
                                         "creatorField": "Creator",
                                         "editDateField": "EditDate",
                                         "editorField": "Editor"}})


OID = {"name": "OBJECTID", "type": "esriFieldTypeOID", "alias": "OBJECTID"}
TRACK = [{"name": n, "type": "esriFieldTypeString", "alias": n}
         for n in ("Creator", "Editor")]
NAME = {"name": "name", "type": "esriFieldTypeString", "alias": "Name",
        "length": 100, "nullable": True, "editable": True}
NEW = {"name": "betreuung", "type": "esriFieldTypeString", "alias": "Betreuung",
       "length": 50, "nullable": True, "editable": True, "defaultValue": "offen",
       "domain": {"type": "codedValue", "name": "BetreuungDomain",
                  "codedValues": [{"name": "Offen", "code": "offen"}]}}
RETYPED = dict(NAME, type="esriFieldTypeInteger")
REALIASED = dict(NAME, alias="Bezeichnung")
GONE = {"name": "alt_feld", "type": "esriFieldTypeString", "alias": "Alt", "length": 10}

src = lyr("Kitas", [OID] + TRACK + [NAME, NEW],
          indexes=[{"name": "ix_b", "fields": "betreuung"},
                   {"name": "ix_oid", "fields": "OBJECTID"}])
tgt = lyr("Kitas", [OID] + TRACK + [NAME, GONE])
d = schema.diff_layer(src, tgt)
ok("new field detected", [f["name"] for f in d["fields_added"]] == ["betreuung"])
ok("removed field detected", [f["name"] for f in d["fields_removed"]] == ["alt_feld"])
ok("system/editor fields ignored",
   not any(f["name"] in ("OBJECTID", "Creator", "Editor")
           for f in d["fields_added"] + d["fields_removed"]))
ok("new index detected", [i["name"] for i in d["indexes_added"]] == ["ix_b"],
   "system-only index ix_oid skipped")

d2 = schema.diff_layer(lyr("Kitas", [OID, RETYPED]), lyr("Kitas", [OID, NAME]))
ok("type change is hard, not additive",
   [f["name"] for f, _ in d2["hard_changed"]] == ["name"] and not d2["fields_added"])

d3 = schema.diff_layer(lyr("Kitas", [OID, REALIASED]), lyr("Kitas", [OID, NAME]))
ok("alias change is a prop change",
   [a for _f, ch in d3["props_changed"] for a, _o, _n in ch] == ["alias"])

ok("identical layers diff to nothing",
   schema.is_empty(schema.diff_layer(lyr("K", [OID, NAME]), lyr("K", [OID, NAME]))))

print("\n== payload shaping ==")
p = schema.field_payload(NEW)
ok("field payload keeps domain + default",
   p["domain"]["name"] == "BetreuungDomain" and p["defaultValue"] == "offen")
ok("field payload drops sqlType", "sqlType" not in p)
ok("length kept for strings", p.get("length") == 50)
ok("length dropped for non-strings",
   "length" not in schema.field_payload(
       {"name": "n", "type": "esriFieldTypeInteger", "alias": "N", "length": 4}))

lp = schema.layer_payload(src)
ok("layer payload strips org-specific keys",
   not any(k in lp for k in ("serviceItemId", "adminLayerInfo", "url", "id",
                             "editFieldsInfo", "indexes")))
ok("layer payload drops system fields",
   [f["name"] for f in lp["fields"]] == ["name", "betreuung"],
   str([f["name"] for f in lp["fields"]]))

print("\n== WITH VALUES back-fill warning ==")
bf = schema.default_backfills([NEW])
ok("plain default is flagged", bool(bf) and bf[0][0] == "betreuung")
ok("WITH VALUES default is not flagged",
   not schema.default_backfills([dict(NEW, defaultValue="'offen' WITH VALUES")]))

print("\n" + ("ALL OFFLINE TESTS PASSED" if not fails
              else f"{len(fails)} FAILURE(S): {fails}"))
sys.exit(1 if fails else 0)
