import geopandas as gpd
import pytest
from shapely.geometry import Polygon

from nature_screening.etl.import_nature_features import normalize_natura_gdf

SQUARE = Polygon([(0, 0), (100, 0), (100, 100), (0, 100), (0, 0)])


def make_wfs_gdf(**columns) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(columns, geometry=[SQUARE], crs="EPSG:3067")


def test_normalize_natura_gdf_reads_site_code_from_wfs_column():
    # Field names as SYKE's WFS actually returns them.
    gdf = make_wfs_gdf(naturatunnus=["FI0100005"], nimisuomi=["Testialue"])

    result = normalize_natura_gdf(gdf, "SAC")

    assert result.loc[0, "source_identifier"] == "FI0100005"
    assert result.loc[0, "name"] == "Testialue"
    assert result.loc[0, "feature_subtype"] == "SAC"


def test_normalize_natura_gdf_fails_without_site_code_column():
    gdf = make_wfs_gdf(nimisuomi=["Testialue"])

    with pytest.raises(RuntimeError, match="no site code column"):
        normalize_natura_gdf(gdf, "SAC")


def test_normalize_natura_gdf_fails_on_missing_site_code_value():
    gdf = make_wfs_gdf(naturatunnus=[None], nimisuomi=["Testialue"])

    with pytest.raises(RuntimeError, match="without a site code"):
        normalize_natura_gdf(gdf, "SAC")
