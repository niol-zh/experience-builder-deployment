# -*- coding: utf-8 -*-
"""Release an ArcGIS Experience Builder app between ArcGIS Online subscriptions.

The modules here are the internals; the entry points are `exb_deploy.py` (CLI)
and `exb_notebook.py` (notebook API) in the project root.

    orgs       arcpy stub, environment detection, dual-org sign-in
    itemmap    deploy_map.json and the prompts that fill it
    appconfig  read, re-point, validate and write an experience config
    schema     feature service schema diff and additive apply
"""

__version__ = "0.1.0"
