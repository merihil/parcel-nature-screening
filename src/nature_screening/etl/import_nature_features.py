import geopandas as gpd
import pandas as pd

from nature_screening.config import settings
from nature_screening.db.write import delete_source_rows, upsert_gdf_to_postgis
from nature_screening.geo.normalize import ensure_valid_multipolygons, pick_column
from nature_screening.geo.wfs import fetch_wfs_layer

# Importing Natura 2000 features

SOURCE_NAME = "syke_natura2000"


def normalize_natura_gdf(
    gdf: gpd.GeoDataFrame,
    subtype: str,
) -> gpd.GeoDataFrame:
    name_column = pick_column(
        gdf,
        ["nimisuomi", "NIMISUOMI", "nimi", "name"],
    )

    # SYKE's WFS returns the site code (e.g. FI0100005) as "naturatunnus";
    # "naturatunn" is the 10-character name the same field gets in shapefiles.
    id_column = pick_column(
        gdf,
        ["naturatunnus", "NATURATUNNUS", "naturatunn", "NATURATUNN", "sitecode", "SITECODE"],
    )

    # The site code is the upsert key: without it every re-import would add
    # duplicate rows, so fail loudly instead of silently writing NULLs.
    if id_column is None:
        raise RuntimeError(
            f"Natura {subtype} layer has no site code column. "
            f"Available columns: {list(gdf.columns)}"
        )

    if gdf[id_column].isna().any():
        raise RuntimeError(f"Natura {subtype} layer has features without a site code.")

    cleaned = gpd.GeoDataFrame(
        {
            "source_name": SOURCE_NAME,
            "feature_type": "natura",
            "feature_subtype": subtype,
            "name": gdf[name_column] if name_column else None,
            "legal_status": "Natura 2000",
            "source_identifier": gdf[id_column],
            "geometry": gdf.geometry,
        },
        geometry="geometry",
        crs="EPSG:3067",
    )

    return ensure_valid_multipolygons(cleaned)


def import_natura_from_wfs(replace: bool = False) -> None:
    wfs_url = settings.syke_natura_wfs_url
    sac_typename = settings.syke_natura_sac_typename
    sci_typename = settings.syke_natura_sci_typename
    spa_typename = settings.syke_natura_spa_typename

    if not wfs_url:
        raise RuntimeError("Missing SYKE_NATURA_WFS_URL in .env")

    layer_configs = [
        ("SAC", sac_typename),
        ("SCI", sci_typename),
        ("SPA", spa_typename),
    ]

    layers = []

    for subtype, type_name in layer_configs:
        if not type_name:
            print(f"Skipping {subtype}: typename missing")
            continue

        print(f"Fetching Natura {subtype}: {type_name}")

        gdf = fetch_wfs_layer(
            url=wfs_url,
            type_name=type_name,
        )

        if gdf.empty:
            print(f"No features returned for {subtype}")
            continue

        layers.append(normalize_natura_gdf(gdf, subtype))

    if not layers:
        raise RuntimeError("No Natura layers were fetched.")

    natura = pd.concat(layers, ignore_index=True)
    natura = gpd.GeoDataFrame(
        natura,
        geometry="geometry",
        crs="EPSG:3067",
    )

    if replace:
        delete_source_rows(
            table="nature_features",
            source_name=SOURCE_NAME,
            schema="core",
        )

    # feature_subtype is part of the key: one site can be both SAC and SPA
    # under the same site code.
    written = upsert_gdf_to_postgis(
        natura,
        table="nature_features",
        conflict_columns=["source_name", "feature_subtype", "source_identifier"],
        schema="core",
    )

    print(f"Imported {written} Natura features into core.nature_features")


if __name__ == "__main__":
    import_natura_from_wfs(replace=True)
