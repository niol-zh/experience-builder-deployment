# -*- coding: utf-8 -*-
"""Build the 'Kindergärten & Kitas Zürich – Erreichbarkeit' Experience Builder app.

Base: FOLDABLE template instance (created separately). This script rewrites the
draft config: data source, theme (Stadt Zürich CD), header, left list panel,
Near Me accessibility analysis, and the attribute table.

Re-runnable: it always rebuilds the same widget/layout ids from the pristine
template snapshot stored next to it, so running twice is idempotent.
"""
import io
import json
import sys
from pathlib import Path
from urllib.parse import quote

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from _gis import connect  # noqa: E402  (stubs arcpy first)
from arcgis.apps.expbuilder import WebExperience  # noqa: E402
from arcgis.features import FeatureLayer  # noqa: E402

HERE = Path(__file__).resolve().parent
ITEM_ID = (HERE / "app_item_id.txt").read_text().strip()
WEBMAP_ID = "9eec73816e2c4b6f89df2d062992e66e"
PORTAL = "https://esrich.maps.arcgis.com"

CI = json.loads((HERE / "ci_spec.json").read_text(encoding="utf-8"))
PRIMARY = CI["primary"]          # Züriblau
LINK = CI["link"]                # Kobaltblau 60
TEXT = CI["text"]
SURFACE_ALT = CI["surface_alt"]
BORDER = CI["border"]
A_OEV = CI["accents"]["oev"]
A_VELO = CI["accents"]["velo"]
A_PARK = CI["accents"]["parking"]
FONT = "Arial"                   # CD fallback for Helvetica Neue LT Pro

MAP_DS = "dataSource_1"
# child data source ids = "<map ds>-<web map layer id>"
LAYERS = {
    "kita": {"lyr": "17e2a5c179a-layer-41", "title": "Kindergärten & Kitas",
             "url": "https://services.arcgis.com/h4GV7Mzy9qkszeGb/arcgis/rest/services/Kindertagesst%C3%A4tte/FeatureServer/0"},
    "oev": {"lyr": "17e2a5c21a6-layer-43", "title": "ÖV-Haltestellen",
            "url": "https://services.arcgis.com/h4GV7Mzy9qkszeGb/arcgis/rest/services/%C3%96V_Haltestellen_Z%C3%BCrich/FeatureServer/3"},
    "velo": {"lyr": "17e2a5c12ad-layer-40", "title": "Veloparkplätze",
             "url": "https://services.arcgis.com/h4GV7Mzy9qkszeGb/arcgis/rest/services/Veloparkpl%C3%A4tze/FeatureServer/2"},
    "park": {"lyr": "17e2a5c1c70-layer-42", "title": "Parkplätze",
             "url": "https://services.arcgis.com/h4GV7Mzy9qkszeGb/arcgis/rest/services/Parkpl%C3%A4tze_Z%C3%BCrich/FeatureServer/1"},
}
for k, v in LAYERS.items():
    v["ds"] = f"{MAP_DS}-{v['lyr']}"

# columns worth showing per layer (table + export), in display order
TABLE_FIELDS = {
    "kita": ["label", "stufe", "strasse", "PLZ", "ort", "link"],
    "oev": ["CHSTNAME", "VTYP", "LINIEN", "HSTTYP", "ZONEN"],
    "velo": ["name", "kategorie", "anzahl_pp", "dach", "sicherheit", "gebuehr", "oeffentlic"],
    "park": ["art", "parkdauer", "gebuehrenp"],
}
SEARCH_FIELDS = {
    "kita": ["label", "strasse", "PLZ"],
    "oev": ["CHSTNAME", "LINIEN"],
    "velo": ["name", "kategorie"],
    "park": ["art"],
}

ESRI2JIMU = {
    "esriFieldTypeOID": "NUMBER", "esriFieldTypeSmallInteger": "NUMBER",
    "esriFieldTypeInteger": "NUMBER", "esriFieldTypeBigInteger": "NUMBER",
    "esriFieldTypeSingle": "NUMBER", "esriFieldTypeDouble": "NUMBER",
    "esriFieldTypeString": "STRING", "esriFieldTypeDate": "DATE",
    "esriFieldTypeGlobalID": "STRING", "esriFieldTypeGUID": "STRING",
    "esriFieldTypeBlob": "UNSUPPORTED", "esriFieldTypeGeometry": "GEOMETRY",
    "esriFieldTypeRaster": "UNSUPPORTED", "esriFieldTypeXML": "UNSUPPORTED",
}


# the web map is LV95 / CH1903+ — the initial map state must use the same SR
LV95 = {"latestWkid": 2056, "wkid": 2056}
# extent of the Kindertagesstätte layer, padded ~700 m
CITY_EXTENT = {"xmin": 2677400.0, "ymin": 1241400.0,
               "xmax": 2688150.0, "ymax": 1254700.0}


def uds(ds_id, fields=None):
    return {"dataSourceId": ds_id, "mainDataSourceId": ds_id,
            "rootDataSourceId": MAP_DS, "fields": fields or []}


def field_expr(ds_id, field, uniqueid):
    """Inline field reference for a text widget, as the builder writes it."""
    expr = {"name": "{%s}" % field,
            "parts": [{"type": "FIELD", "exp": "{%s}" % field,
                       "dataSourceId": ds_id, "jimuFieldName": field,
                       "isFromRepeatedDataSourceContext": True}]}
    enc = quote(json.dumps(expr, separators=(",", ":"), ensure_ascii=False), safe="")
    bom = "﻿"
    return (f'<exp data-uniqueid="{uniqueid}" data-dsid="{ds_id}" data-expression="{enc}">'
            f'{bom}<span contenteditable="false">{bom}{{{field}}}{bom}</span>{bom}</exp>')


def text_style(size, color=TEXT, bold=False):
    return {"fontFamily": FONT, "fontBold": bold, "fontItalic": False,
            "fontUnderline": False, "fontStrike": False,
            "fontColor": color, "fontSize": size}


# ---------------------------------------------------------------- layer schemas
def load_schemas(gis):
    out = {}
    for key, meta in LAYERS.items():
        p = FeatureLayer(meta["url"], gis).properties
        flds = []
        for f in p.fields:
            jf = {"jimuName": f["name"], "name": f["name"],
                  "type": ESRI2JIMU.get(f["type"], "STRING"),
                  "esriType": f["type"], "alias": f.get("alias") or f["name"]}
            flds.append(jf)
        out[key] = {"fields": flds, "oid": p.objectIdField}
        print(f"  schema {key}: {len(flds)} fields")
    return out


# ------------------------------------------------------------------ build parts
def build(d, schemas):
    W = d["widgets"]
    L = d["layouts"]

    # -- 1. data source -------------------------------------------------------
    d["dataSources"] = {
        MAP_DS: {"id": MAP_DS, "type": "WEB_MAP",
                 "sourceLabel": "Kindergärten & Kitas Zürich",
                 "itemId": WEBMAP_ID, "portalUrl": PORTAL}
    }

    # -- 2. theme (Stadt Zürich CD) ------------------------------------------
    d["theme"] = "themes/default/"
    d["customTheme"] = {
        "colors": {"primary": PRIMARY, "secondary": SURFACE_ALT},
        "focusedStyles": {"color": "rgba(15,5,160,0.85)"},
    }
    d["sharedThemeVariables"] = {
        "header": {"bg": PRIMARY, "color": "#ffffff"},
        "body": {"bg": "#ffffff", "color": TEXT, "link": LINK},
        "button": {"bg": PRIMARY, "color": "#ffffff"},
        "logo": {"small": CI["logo_url"], "link": "https://www.stadt-zuerich.ch/"},
    }

    # -- 3. header bar -------------------------------------------------------
    W["widget_1"]["style"]["background"]["color"] = PRIMARY
    # logo: square crop removed, plain fit
    W["widget_2"]["config"]["functionConfig"]["imageParam"] = {
        "imgSourceType": "BY_UPLOAD",
        "url": "${appResourceUrl}/images/widget_2/stadt-zuerich-weiss.svg",
        "originalUrl": "${appResourceUrl}/images/widget_2/stadt-zuerich-weiss.svg",
        "fileName": "stadt-zuerich-weiss.svg",
        "originalName": "stadt-zuerich-weiss.svg",
        "fileFormat": "image/svg+xml",
        "originalId": "stadtzuerichlogo",
        "originalWidth": 250, "originalHeight": 82,
    }
    W["widget_2"]["config"]["functionConfig"]["altText"] = "Logo Stadt Zürich"
    W["widget_2"]["config"]["functionConfig"]["scale"] = "Fit"
    W["widget_2"]["config"]["functionConfig"]["linkParam"] = {
        "linkType": "WEB_ADDRESS", "value": "https://www.stadt-zuerich.ch/",
        "openType": "_blank"}
    W["widget_3"]["config"]["text"] = (
        '<p><span style="font-size: 22px; color: rgb(255, 255, 255); '
        'font-family: Arial, Helvetica, sans-serif;"><strong>'
        "Kindergärten &amp; Kitas Zürich</strong></span></p>")
    W["widget_4"]["config"]["text"] = (
        '<p><span style="font-size: 14px; color: rgb(255, 255, 255); '
        'font-family: Arial, Helvetica, sans-serif;">'
        "Standorte finden und ihre Erreichbarkeit beurteilen</span></p>")

    # the Zürich wordmark is wide (250x82) — give it room and shift the texts right.
    # Everything stays left-anchored and vertically centred, exactly as the
    # template positions it; only the x offsets change.
    for lid in ("layout_1", "layout_21", "layout_28"):
        c = L[lid]["content"]
        c["0"]["bbox"].update({"left": "16px", "width": "140px", "height": "40px"})
        c["1"]["bbox"].update({"left": "176px", "width": "300.00px", "height": "34px"})
        c["2"]["bbox"].update({"left": "486.00px", "width": "420.00px", "height": "26px"})

    # -- 4. map --------------------------------------------------------------
    W["widget_6"]["config"]["initialMapDataSourceID"] = MAP_DS
    W["widget_6"]["config"]["toolConfig"] = {
        "canZoom": True, "canHome": True, "canSearch": False,
        "canScaleBar": True, "canCompass": False}
    W["widget_6"]["useDataSources"] = [{"dataSourceId": MAP_DS, "mainDataSourceId": MAP_DS}]
    # the web map itself opens at ~20 m scale; start on the whole city instead
    ext = dict(CITY_EXTENT, spatialReference=LV95)
    W["widget_6"]["config"]["isUseCustomMapState"] = True
    W["widget_6"]["config"]["initialMapState"] = {
        "viewPoint": {
            "rotation": 0, "scale": 60000,
            "targetGeometry": {
                "x": (CITY_EXTENT["xmin"] + CITY_EXTENT["xmax"]) / 2,
                "y": (CITY_EXTENT["ymin"] + CITY_EXTENT["ymax"]) / 2,
                "spatialReference": LV95},
        },
        "extent": ext,
        "rotation": 0, "viewType": "2d",
    }

    # -- 5. map search (searches all layers of the web map) -------------------
    W["widget_22"]["config"] = {
        "searchResultView": "Result_Panel", "arrangementStyle": "Style1",
        "searchResultStyle": "Classic", "maxSuggestions": 6,
        "recentSearchesMaxNumber": 6, "resultMaxNumber": 6,
        "enableFiltering": True, "sourceType": "MapCentric",
        "dataSourceConfigWithMapCentric": {f"widget_6-{MAP_DS}": None},
        "datasourceConfig": [], "isAutoSelectFirstResult": True,
        "hint": "Adresse, Kindergarten oder Haltestelle suchen",
    }
    W["widget_22"]["useMapWidgetIds"] = ["widget_6"]
    W["widget_22"]["useUtilities"] = []

    # -- 6. layers / legend labels ------------------------------------------
    W["widget_8"]["label"] = "Kartenebenen"
    W["widget_9"]["label"] = "Legende"

    # -- 7. Near Me: the accessibility analysis ------------------------------
    def prox(key, color, note):
        meta = LAYERS[key]
        return {
            "useDataSource": {"dataSourceId": meta["ds"], "mainDataSourceId": meta["ds"],
                              "rootDataSourceId": MAP_DS},
            "label": meta["title"],
            "analysisInfo": {
                "analysisId": "acc_" + key,
                "analysisType": "proximity",
                "sortFeaturesByDistance": True,
                "expandOnOpen": True,
                "expandFeatureDetails": False,
                "highlightResultsOnMap": True,
                "highlightColorOnMap": color,
                "fieldsToExport": TABLE_FIELDS[key],
                "displayFeatureCount": True,
                "displayAnalysisIcon": True,
                "noResultsFoundText": note,
            },
        }

    near_me = {
        "id": "widget_10", "uri": "widgets/arcgis/near-me/", "version": "1.21.0",
        "label": "Erreichbarkeit",
        "config": {
            "useMapWidget": True,
            "generalSettings": {
                "highlightColor": PRIMARY,
                "searchAreaSymbol": {
                    "type": "esriSFS", "style": "esriSFSSolid",
                    "color": [15, 5, 160, 38],
                    "outline": {"type": "esriSLS", "style": "esriSLSSolid",
                                "color": [15, 5, 160, 255], "width": 1.5},
                },
                "keepResultsWhenClosed": True,
                "noResultsFoundText": "Im gewählten Umkreis wurde nichts gefunden.",
                "noResultMsgStyleSettings": text_style("13px"),
                "promptTextMessage": ("Standort auf der Karte setzen – z. B. auf einen "
                                     "Kindergarten – und den Umkreis wählen. Die Liste zeigt "
                                     "ÖV-Haltestellen, Veloparkplätze und Parkplätze mit ihrer "
                                     "Distanz zum Standort."),
                "promptTextMsgStyleSettings": text_style("13px"),
                "urlParametersEnabled": True,
            },
            "configInfo": {
                MAP_DS: {
                    "analysisSettings": {
                        "layersInfo": [
                            prox("oev", A_OEV, "Keine ÖV-Haltestelle im Umkreis."),
                            prox("velo", A_VELO, "Keine Veloparkplätze im Umkreis."),
                            prox("park", A_PARK, "Keine Parkplätze im Umkreis."),
                        ],
                        "displayFeatureCount": True,
                        "displayAnalysisIcon": True,
                        "displayMapSymbols": True,
                        "showDistFromInputLocation": True,
                        "onlyShowLayersResult": False,
                        "displayAllLayersResult": True,
                        "enableProximitySearch": False,
                        "saveFeatures": {
                            "saveInputLocation": False,
                            "pointFeature": {"enabled": False, "useDataSource": None},
                            "polylineFeature": {"enabled": False, "useDataSource": None},
                            "polygonFeature": {"enabled": False, "useDataSource": None},
                            "searchAreaFeature": {"enabled": False, "useDataSource": None},
                        },
                        "displayAllLayersResultOnMap": True,
                    },
                    "searchSettings": {
                        "headingLabel": "Standort",
                        "bufferDistance": 400,
                        "distanceUnits": "meters",
                        "showDistanceSettings": True,
                        "sketchTools": {"showPoint": True, "showPolyline": False,
                                        "showPolygon": True},
                        "activeToolWhenWidgetOpens": "point",
                        "searchByActiveMapArea": False,
                        "includeFeaturesOutsideMapArea": False,
                        "headingLabelStyle": text_style("14px", TEXT, True),
                        "showInputAddress": True,
                    },
                }
            },
        },
        "useMapWidgetIds": ["widget_6"],
        "useDataSources": [uds(LAYERS[k]["ds"], TABLE_FIELDS[k]) for k in ("oev", "velo", "park")],
        "outputDataSources": [],
    }
    W["widget_10"] = near_me

    # -- 8. basemap gallery ---------------------------------------------------
    W["widget_11"] = {
        "id": "widget_11", "uri": "widgets/arcgis/basemap-gallery/", "version": "1.21.0",
        "label": "Hintergrundkarte", "config": {"itemDisplayNumber": 8},
        "useMapWidgetIds": ["widget_6"],
    }

    # -- 9. controller: Erreichbarkeit first, with labels ---------------------
    W["widget_5"]["widgets"] = ["widget_10", "widget_8", "widget_9", "widget_11"]
    # icons only: four labelled buttons would outgrow the template's header slot
    # on narrower screens. The widget labels above become hover tooltips.
    W["widget_5"]["config"]["appearance"]["card"]["showLabel"] = False
    W["widget_5"]["config"]["behavior"]["onlyOpenOne"] = True
    for lid in ("layout_2", "layout_22", "layout_29"):
        L[lid]["order"] = ["0", "1", "2", "3"]
        L[lid]["content"] = {
            "0": {"type": "WIDGET", "widgetId": "widget_10", "setting": {"order": 0}},
            "1": {"type": "WIDGET", "widgetId": "widget_8", "setting": {"order": 1}},
            "2": {"type": "WIDGET", "widgetId": "widget_9", "setting": {"order": 2}},
            "3": {"type": "WIDGET", "widgetId": "widget_11", "setting": {"order": 3}},
        }
    # the template's fixed 1040px offset lands the controller on top of the logo;
    # a percentage keeps it on the right at any window width
    for lid in ("layout_1", "layout_21", "layout_28"):
        L[lid]["content"]["3"]["bbox"].update({"left": "76%", "width": "200.00px"})
    d["controllerPanels"] = {"widget_5": {"position": "TOP_RIGHT", "width": "380px",
                                          "height": "82%", "offsetX": 0, "offsetY": 80}}

    # -- 10. left panel: intro text + searchable list ------------------------
    kita = LAYERS["kita"]
    W["widget_31"] = {
        "id": "widget_31", "uri": "widgets/common/text/", "version": "1.21.0",
        "label": "Hinweis",
        "config": {"text": (
            '<p><span style="font-size: 13px; color: rgb(42, 42, 42); '
            'font-family: Arial, Helvetica, sans-serif;">'
            "147 Kindergärten, Kitas und Schulklassen der Stadt Zürich. Eintrag "
            "suchen oder auswählen, um den Standort auf der Karte zu zeigen – die "
            "Erreichbarkeit prüfen Sie oben rechts unter "
            "<strong>Erreichbarkeit</strong>.</span></p>"),
            "style": {"verticalAlign": "start", "wrap": True, "padding": "p-2"}},
    }
    # the <exp> elements must sit directly inside the paragraph (as the builder
    # writes them); styling goes on the <p> so nothing wraps the placeholder.
    W["widget_33"] = {
        "id": "widget_33", "uri": "widgets/common/text/", "version": "1.21.0",
        "label": "Name",
        "config": {"text": '<p style="font-size: 14px; color: rgb(15, 5, 160); '
                           'font-family: Arial, Helvetica, sans-serif;"><strong>'
                           + field_expr(kita["ds"], "label", "a1b2c3d4_1111_4a1b_9c1d_kitalabel01")
                           + "</strong></p>",
                   "style": {"verticalAlign": "start", "wrap": True, "padding": "p-0"}},
        "useDataSources": [uds(kita["ds"], ["label"])],
        "useDataSourcesEnabled": True,
    }
    W["widget_34"] = {
        "id": "widget_34", "uri": "widgets/common/text/", "version": "1.21.0",
        "label": "Adresse",
        "config": {"text": '<p style="font-size: 12px; color: rgb(64, 64, 64); '
                           'font-family: Arial, Helvetica, sans-serif;">'
                           + field_expr(kita["ds"], "stufe", "a1b2c3d4_2222_4a1b_9c1d_kitastufe02")
                           + "&nbsp;·&nbsp;"
                           + field_expr(kita["ds"], "strasse", "a1b2c3d4_3333_4a1b_9c1d_kitastras03")
                           + ",&nbsp;"
                           + field_expr(kita["ds"], "PLZ", "a1b2c3d4_4444_4a1b_9c1d_kitaplz0004")
                           + "&nbsp;Zürich</p>",
                   "style": {"verticalAlign": "start", "wrap": True, "padding": "p-0"}},
        "useDataSources": [uds(kita["ds"], ["stufe", "strasse", "PLZ"])],
        "useDataSourcesEnabled": True,
    }
    # list item card layout
    L["layout_106"] = {
        "type": "FIXED", "order": ["0", "1"],
        "content": {
            "0": {"type": "WIDGET", "widgetId": "widget_33",
                  "bbox": {"left": "10px", "right": "10px", "top": "6px", "bottom": "30px",
                           "width": "94%", "height": "34px"},
                  "setting": {"lockParent": True, "vCenter": False, "hCenter": False,
                              "autoProps": {"width": True, "height": "CUSTOM", "left": True,
                                            "right": True, "top": True, "bottom": False}}},
            "1": {"type": "WIDGET", "widgetId": "widget_34",
                  "bbox": {"left": "10px", "right": "10px", "top": "40px", "bottom": "6px",
                           "width": "94%", "height": "22px"},
                  "setting": {"lockParent": True, "vCenter": False, "hCenter": False,
                              "autoProps": {"width": True, "height": "CUSTOM", "left": True,
                                            "right": True, "top": True, "bottom": False}}},
        },
    }
    W["widget_32"] = {
        "id": "widget_32", "uri": "widgets/common/list/", "version": "1.21.0",
        "label": "Standortliste",
        "config": {
            "maxItems": 200, "space": 6, "verticalSpace": 6, "horizontalSpace": 6,
            "itemsPerPage": 20, "isItemStyleConfirm": True, "isInitialed": True,
            "pageStyle": "SCROLL", "itemStyle": "STYLE5", "hoverType": "HOVER1",
            "selectedStyle": "STYLE0", "differentOddEven": False, "scrollBarOpen": True,
            "direction": "VERTICAL", "alignType": "CENTER", "scrollStep": 2,
            "layoutType": "ROW", "keepAspectRatio": False, "lockItemRatio": False,
            "cardConfigs": {
                "DEFAULT": {"cardSize": {"LARGE": {"width": 320, "height": 70}},
                            "enable": True, "listLayout": "Custom",
                            "backgroundStyle": {"color": "#ffffff",
                                                "border": {"type": "solid", "color": BORDER,
                                                           "width": "1px"}}},
                "HOVER": {"cardSize": {"LARGE": {"width": 320, "height": 70}},
                          "enable": True, "listLayout": "Auto",
                          "backgroundStyle": {"color": SURFACE_ALT,
                                              "border": {"type": "solid", "color": BORDER,
                                                         "width": "1px"}}},
                "SELECTED": {"cardSize": {"LARGE": {"width": 320, "height": 70}},
                             "selectionMode": "SINGLE", "listLayout": "Auto",
                             "backgroundStyle": {"color": "#ffffff",
                                                 "border": {"type": "solid", "color": PRIMARY,
                                                            "width": "2px"}}},
            },
            "style": {"id": "default"},
            "isCheckEmptyTemplate": False,
            "searchOpen": True,
            "searchFields": SEARCH_FIELDS["kita"],
            "searchHint": "Name, Strasse oder PLZ suchen",
            "filterOpen": True,
            "filter": {
                "logicalOperator": "AND",
                "parts": [{
                    "type": "SINGLE", "jimuFieldName": "stufe",
                    "operator": "STRING_OPERATOR_IS",
                    "valueOptions": {"isValid": True, "sourceType": "UNIQUE",
                                     "inputEditor": "SIMPLE_SELECT", "value": None},
                    "displayType": "USE_ASK_FOR_VALUE",
                    "askForValueOptions": {"label": "Stufe", "display": "BLOCK", "hint": "",
                                           "cascade": "NONE", "isEmptyOptionHidden": False},
                    "displayLabel": None, "caseSensitive": False,
                }],
                "sql": "", "displaySQL": "(stufe = ?)",
            },
            "sortOpen": True,
            "sorts": [{"jimuFieldName": "label", "order": "ASC"}],
            "showRecordCount": True,
            "hidePageTotal": False,
            "showClearSelected": True,
            "showSelectedOnlyOpen": True,
            "isShowAutoRefresh": False,
            "noDataMessage": "Keine Einträge gefunden.",
            "filters": None,
        },
        "layouts": {"DEFAULT": {"LARGE": "layout_106"}},
        "useDataSourcesEnabled": True,
        "useDataSources": [uds(kita["ds"], ["label", "stufe", "strasse", "PLZ", "ort", "link"])],
        "outputDataSources": [],
        "dataActions": {"zoomToFeature": {"enabled": True,
                                          "actions": {"widget_6": {"enabled": True}}},
                        "setFilter": {"enabled": True}},
        "style": {"borderRadius": None,
                  "border": {"color": None, "type": "solid", "width": "0px"},
                  "background": {"color": "#ffffff", "fillType": "fill"},
                  "boxShadow": {"presetStyle": "shadow-none"}},
    }

    # -- 11. new sidebar: list on the left, map on the right ------------------
    def panel_layout(lid):
        return {"type": "FIXED", "order": ["0", "1"], "content": {
            "0": {"type": "WIDGET", "widgetId": "widget_31",
                  "bbox": {"left": "0%", "right": "0%", "top": "0px", "width": "100%",
                           "height": "84px"},
                  "setting": {"autoProps": {"left": True, "right": True, "top": True,
                                            "bottom": False, "width": "STRETCH"}}},
            "1": {"type": "WIDGET", "widgetId": "widget_32",
                  "bbox": {"left": "0%", "right": "0%", "top": "84px", "bottom": "0px",
                           "width": "100%", "height": "auto"},
                  "setting": {"autoProps": {"left": True, "right": True, "top": True,
                                            "bottom": True, "width": "STRETCH",
                                            "height": "STRETCH"}}},
        }}

    def map_layout(lid):
        return {"type": "FIXED", "order": ["0"], "content": {
            "0": {"type": "WIDGET", "widgetId": "widget_6",
                  "bbox": {"left": "0%", "right": "0%", "top": "0%", "bottom": "0%",
                           "width": "100%", "height": "100%"},
                  "setting": {"autoProps": {"left": False, "right": False, "top": False,
                                            "bottom": False, "width": "STRETCH",
                                            "height": "STRETCH"}}},
        }}

    L["layout_100"] = panel_layout("layout_100")   # FIRST  LARGE
    L["layout_101"] = map_layout("layout_101")     # SECOND LARGE
    L["layout_102"] = panel_layout("layout_102")   # FIRST  MEDIUM
    L["layout_103"] = map_layout("layout_103")     # SECOND MEDIUM
    L["layout_104"] = panel_layout("layout_104")   # FIRST  SMALL
    L["layout_105"] = map_layout("layout_105")     # SECOND SMALL

    W["widget_30"] = {
        "id": "widget_30", "uri": "widgets/layout/sidebar/", "version": "1.21.0",
        "label": "Panel links",
        "config": {
            # defaultState 1 = the collapsible side (FIRST) starts open
            "direction": "HORIZONTAL", "collapseSide": "FIRST", "overlay": False,
            "size": "340px", "resizable": True, "defaultState": 1,
            "divider": {"visible": True,
                        "lineStyle": {"type": "solid", "color": BORDER, "width": "1px"}},
            "toggleBtn": {
                "visible": True, "icon": "LEFT", "offsetX": -15, "offsetY": 0,
                "position": "CENTER", "iconSize": 14, "width": 15, "height": 40,
                "template": "rect",
                "border": {"type": "solid", "color": BORDER, "width": "1px"},
                "color": {"normal": {"icon": {"useTheme": False, "color": PRIMARY},
                                     "bg": {"useTheme": False, "color": "#ffffff",
                                            "opacity": 0.9}},
                          "hover": {"bg": {"useTheme": False, "color": SURFACE_ALT}}},
                "expandStyle": {"style": {"borderRadius": "0 4px 4px 0"}},
                "collapseStyle": {"style": {"borderRadius": "0 4px 4px 0"}},
            },
        },
        "layouts": {
            "FIRST": {"LARGE": "layout_100", "MEDIUM": "layout_102", "SMALL": "layout_104"},
            "SECOND": {"LARGE": "layout_101", "MEDIUM": "layout_103", "SMALL": "layout_105"},
        },
    }
    # hand the map slot of every breakpoint over to the new sidebar
    for lid in ("layout_16", "layout_19", "layout_26"):
        L[lid]["content"]["1"]["widgetId"] = "widget_30"

    # -- 12. attribute table -------------------------------------------------
    layers_config = []
    for key in ("kita", "oev", "velo", "park"):
        meta = LAYERS[key]
        sch = schemas[key]
        show = TABLE_FIELDS[key]
        all_fields = [dict(f) for f in sch["fields"]]
        table_fields = []
        for name in show:
            src = next((f for f in sch["fields"] if f["name"] == name), None)
            if src is None:
                print(f"  !! {key}: field {name} missing, skipped")
                continue
            table_fields.append(dict(src, editAuthority=False, editable=False, visible=True))
        layers_config.append({
            "id": f"{meta['ds']}-1",
            "name": meta["title"],
            "useDataSource": uds(meta["ds"], show),
            "allFields": all_fields,
            "tableFields": table_fields,
            "overrideGeneralSettings": False,
            "enableAttachments": False,
            "enableEdit": False,
            "allowCsv": True,
            "enableSearch": True,
            "searchFields": SEARCH_FIELDS[key],
            "enableRefresh": True,
            "enableShowHideColumn": True,
            "enableSelect": True,
            "enableDelete": False,
            "selectMode": "SINGLE",
            "showCount": True,
            "headerFontSetting": {"backgroundColor": SURFACE_ALT, "fontSize": 14,
                                  "bold": True, "color": TEXT},
            "columnSetting": {"responsiveType": "AUTO", "columnWidth": 200,
                              "wrapText": False, "textAlign": "start"},
            # CUSTOM, not WEBMAP: honour the columns/aliases configured above
            # instead of inheriting the web map's popup field list
            "layerHonorMode": "CUSTOM",
        })
    W["widget_13"].update({
        "label": "Tabelle",
        "config": {
            "layersConfig": layers_config,
            "arrangeType": "TABS",
            "tableMode": "LAYER",
            "enableMapExtentFilter": True,
            "defaultExtentFilterEnabled": False,
            "enableRelatedRecords": False,
            "enableHighlightOnHover": True,
            "description": "",
            "enableAttachments": False,
            "columnSetting": {"responsiveType": "AUTO", "columnWidth": 200,
                              "wrapText": False, "textAlign": "start"},
            "headerFontSetting": {"backgroundColor": SURFACE_ALT, "fontSize": 14,
                                  "bold": True, "color": TEXT},
            "enableSelect": True, "selectMode": "SINGLE", "enableRefresh": True,
            "enableDelete": False, "enableShowHideColumn": True, "showCount": True,
            "pagingStyle": "SCROLL", "pageSize": 50, "allowCsv": True,
        },
        "useMapWidgetIds": ["widget_6"],
        "useDataSources": [uds(LAYERS[k]["ds"], TABLE_FIELDS[k])
                           for k in ("kita", "oev", "velo", "park")],
        "dataActions": {"showOnMap": {"enabled": True}},
    })
    # bottom sidebar holding the table: start open so the table is discoverable
    for wid in ("widget_12", "widget_14", "widget_16"):
        W[wid]["config"]["divider"]["lineStyle"]["color"] = BORDER
        W[wid]["config"]["toggleBtn"]["color"]["normal"]["icon"] = {
            "useTheme": False, "color": PRIMARY}
        W[wid]["config"]["overlay"] = False
        W[wid]["config"]["size"] = "260px"
        W[wid]["config"]["defaultState"] = 1

    # -- 13. splash ----------------------------------------------------------
    W["widget_20"]["config"]["text"] = (
        '<p><strong><span style="font-size: 20px; color: rgb(15, 5, 160); '
        'font-family: Arial, Helvetica, sans-serif;">'
        "Kindergärten &amp; Kitas Zürich</span></strong></p>")
    W["widget_21"]["config"]["text"] = (
        '<p><span style="font-size: 14px; color: rgb(42, 42, 42); '
        'font-family: Arial, Helvetica, sans-serif;">'
        "Diese Anwendung zeigt die Kindergärten, Kitas und Schulklassen der Stadt "
        "Zürich und hilft, ihre Erreichbarkeit zu beurteilen.</span></p>"
        '<p><span style="font-size: 14px; color: rgb(42, 42, 42); '
        'font-family: Arial, Helvetica, sans-serif;">'
        "<strong>Liste links</strong> – Standort suchen, filtern und auf der Karte zeigen.<br/>"
        "<strong>Erreichbarkeit</strong> (oben rechts) – Standort auf der Karte setzen und "
        "ÖV-Haltestellen, Veloparkplätze und Parkplätze im gewählten Umkreis mit Distanz "
        "auflisten.<br/>"
        "<strong>Tabelle unten</strong> – alle Daten sortieren, durchsuchen und exportieren."
        "</span></p>")
    W["widget_19"]["config"]["functionConfig"]["imageParam"] = {
        "imgSourceType": "BY_UPLOAD",
        "url": "${appResourceUrl}/images/widget_19/stadt-zuerich.svg",
        "originalUrl": "${appResourceUrl}/images/widget_19/stadt-zuerich.svg",
        "fileName": "stadt-zuerich.svg", "originalName": "stadt-zuerich.svg",
        "fileFormat": "image/svg+xml", "originalId": "stadtzuerichlogoblau",
        "originalWidth": 250, "originalHeight": 82,
    }
    W["widget_19"]["config"]["functionConfig"]["altText"] = "Logo Stadt Zürich"
    W["widget_19"]["config"]["functionConfig"]["scale"] = "Fit"
    d["dialogs"]["dialog_1"]["dialogBackground"]["color"] = "#ffffff"
    # Splash slot geometry, restated in full (not patched) so a re-run always
    # lands on the same values. These are the template's own boxes — which the
    # dialog renders correctly — except the image box: the template makes it
    # 120px tall and stretched, which blows the 250x82 wordmark past the frame.
    sc = L["layout_32"]["content"]
    sc["6"]["bbox"] = {"left": 20, "right": 20, "top": "45px", "bottom": "41.0525%",
                       "width": "91.6318%", "height": "52px"}
    sc["6"]["setting"] = {"style": {}, "vCenter": False, "hCenter": False,
                          "lockParent": False,
                          "autoProps": {"right": False, "left": True, "width": "STRETCH"}}
    sc["7"]["bbox"] = {"left": "20px", "right": "90.7%", "top": "180.00px",
                       "bottom": "53.1%", "width": "36px", "height": "27px"}
    sc["7"]["setting"] = {"style": {}, "vCenter": False, "hCenter": False,
                          "lockParent": False,
                          "autoProps": {"width": "AUTO", "left": False, "right": True,
                                        "top": False, "bottom": True}}
    sc["8"]["bbox"] = {"left": "20px", "right": "20px", "top": "220px", "bottom": "-0.0%",
                       "width": "93.3%", "height": "210.00px"}
    sc["8"]["setting"] = {"style": {}, "vCenter": False, "hCenter": False,
                          "lockParent": False,
                          "autoProps": {"right": False, "left": True, "width": "STRETCH",
                                        "height": "CUSTOM", "top": False, "bottom": True}}

    # -- 14. app metadata ----------------------------------------------------
    d["attributes"] = {"portalUrl": PORTAL}
    return d


# ------------------------------------------------------------------- integrity
def check(d):
    problems = []
    W, L, DS = d["widgets"], d["layouts"], d["dataSources"]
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
            root = u.get("rootDataSourceId") or u.get("dataSourceId")
            if root.split("-")[0] not in DS:
                problems.append(f"{wid}: unknown data source {u.get('dataSourceId')}")
        for slot, bps in (w.get("layouts") or {}).items():
            for bp, lid in bps.items():
                if lid not in L:
                    problems.append(f"{wid}.{slot}.{bp}: layout {lid} missing")
        for mid in w.get("useMapWidgetIds") or []:
            if mid not in W:
                problems.append(f"{wid}: map widget {mid} missing")
    for wid in W.get("widget_5", {}).get("widgets", []):
        if wid not in W:
            problems.append(f"controller lists missing widget {wid}")
    for pid, page in d["pages"].items():
        for bp, lid in page.get("layout", {}).items():
            if lid not in L:
                problems.append(f"page {pid}.{bp}: layout {lid} missing")
    txt = json.dumps(d, ensure_ascii=False)
    json.loads(txt)
    assert d["exbVersion"] == "1.21.0", "exbVersion changed"
    return problems


def main():
    gis = connect()
    print("signed in as", gis.users.me.username)
    exp = WebExperience(item=ITEM_ID, gis=gis)

    print("backing up current config ...")
    exp.item.resources.export(save_path=str(HERE), file_name="backup_resources.zip")

    print("loading layer schemas ...")
    schemas = load_schemas(gis)

    d = exp._draft
    build(d, schemas)

    problems = check(d)
    if problems:
        print("INTEGRITY PROBLEMS:")
        for p in problems:
            print("  -", p)
        sys.exit(1)
    print("integrity checks passed")

    (HERE / "draft_out.json").write_text(json.dumps(d, indent=1, ensure_ascii=False),
                                        encoding="utf-8")
    exp.save(publish=False)
    print("draft saved ->", f"https://experience.arcgis.com/builder/?id={exp.itemid}")


if __name__ == "__main__":
    main()
