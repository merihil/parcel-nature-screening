import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, Polygon
from sqlalchemy import text

from nature_screening.analysis.indicators import (
    get_natura_overlap,
    get_nearest_natura_distance,
)
from nature_screening.db.connection import get_engine
from nature_screening.db.queries import get_parcel_geometry
from nature_screening.db.write import upsert_gdf_to_postgis
from nature_screening.geo.aoi import resolve_aoi

pytestmark = pytest.mark.integration

TEST_SQUARE = MultiPolygon(
    [Polygon([(100000, 6700000), (100100, 6700000), (100100, 6700100), (100000, 6700100)])]
)


def test_get_parcel_geometry_returns_none_for_unknown_property_id():
    assert get_parcel_geometry("999-999-9999-9999") is None


def test_get_parcel_geometry_roundtrips_inserted_geometry(clean_test_parcel):
    property_id = clean_test_parcel

    with get_engine().begin() as connection:
        connection.execute(
            text("""
                INSERT INTO core.parcels (property_id, municipality_code, area_m2, source_name, geom)
                VALUES (:property_id, '999', 10000, 'test', ST_GeomFromText(:wkt, 3067))
                """),
            {"property_id": property_id, "wkt": TEST_SQUARE.wkt},
        )

    result = get_parcel_geometry(property_id)

    assert result is not None
    assert result.geom_type == "MultiPolygon"
    assert result.equals(TEST_SQUARE)


def test_upsert_gdf_to_postgis_inserts_then_updates_on_conflict(clean_test_parcel):
    property_id = clean_test_parcel
    gdf = gpd.GeoDataFrame(
        {
            "property_id": [property_id],
            "municipality_code": ["999"],
            "area_m2": [10000.0],
            "source_name": ["test"],
        },
        geometry=[TEST_SQUARE],
        crs="EPSG:3067",
    )

    written = upsert_gdf_to_postgis(gdf, table="parcels", conflict_columns=["property_id"])
    assert written == 1

    with get_engine().connect() as connection:
        row = connection.execute(
            text("SELECT municipality_code FROM core.parcels WHERE property_id = :pid"),
            {"pid": property_id},
        ).one()
    assert row.municipality_code == "999"

    # Same property_id, changed attribute — should update in place, not duplicate.
    gdf.loc[0, "municipality_code"] = "888"
    upsert_gdf_to_postgis(gdf, table="parcels", conflict_columns=["property_id"])

    with get_engine().connect() as connection:
        rows = connection.execute(
            text("SELECT municipality_code FROM core.parcels WHERE property_id = :pid"),
            {"pid": property_id},
        ).all()
    assert len(rows) == 1
    assert rows[0].municipality_code == "888"


def test_resolve_aoi_with_property_id_against_real_row(clean_test_parcel):
    property_id = clean_test_parcel

    with get_engine().begin() as connection:
        connection.execute(
            text("""
                INSERT INTO core.parcels (property_id, municipality_code, area_m2, source_name, geom)
                VALUES (:property_id, '999', 10000, 'test', ST_GeomFromText(:wkt, 3067))
                """),
            {"property_id": property_id, "wkt": TEST_SQUARE.wkt},
        )

    aoi = resolve_aoi(property_id=property_id, buffer_m=50)

    assert aoi.source == "property_id"
    expected_bounds = TEST_SQUARE.buffer(50).bounds
    assert aoi.bbox == pytest.approx(expected_bounds)


# Far outside Finland (and any real Natura area) so the dev database's real
# Natura data can never be "nearer" than the test areas.
FAR_PARCEL = MultiPolygon(
    [Polygon([(-2000000, 1000000), (-1999900, 1000000), (-1999900, 1000100), (-2000000, 1000100)])]
)
NATURA_300M_EAST = MultiPolygon(
    [Polygon([(-1999600, 1000000), (-1999500, 1000000), (-1999500, 1000100), (-1999600, 1000100)])]
)
NATURA_1KM_EAST = MultiPolygon(
    [Polygon([(-1998900, 1000000), (-1998800, 1000000), (-1998800, 1000100), (-1998900, 1000100)])]
)
TEST_NATURA_SOURCE = "test_natura"


@pytest.fixture
def clean_test_natura():
    def _delete():
        with get_engine().begin() as connection:
            connection.execute(
                text("DELETE FROM core.nature_features WHERE source_name = :source_name"),
                {"source_name": TEST_NATURA_SOURCE},
            )

    _delete()
    yield TEST_NATURA_SOURCE
    _delete()


def test_get_nearest_natura_distance_picks_closest_area(clean_test_parcel, clean_test_natura):
    property_id = clean_test_parcel

    with get_engine().begin() as connection:
        connection.execute(
            text("""
                INSERT INTO core.parcels (property_id, municipality_code, area_m2, source_name, geom)
                VALUES (:property_id, '999', 10000, 'test', ST_GeomFromText(:wkt, 3067))
                """),
            {"property_id": property_id, "wkt": FAR_PARCEL.wkt},
        )
        for name, geometry in [("Far", NATURA_1KM_EAST), ("Near", NATURA_300M_EAST)]:
            connection.execute(
                text("""
                    INSERT INTO core.nature_features
                        (source_name, feature_type, feature_subtype, name, geom)
                    VALUES (:source_name, 'natura', 'SAC', :name, ST_GeomFromText(:wkt, 3067))
                    """),
                {"source_name": clean_test_natura, "name": name, "wkt": geometry.wkt},
            )

    result = get_nearest_natura_distance(property_id)

    assert result["nearest_natura_name"] == "Near"
    assert result["nearest_natura_type"] == "SAC"
    assert result["nearest_natura_distance_m"] == pytest.approx(300)


def test_natura_upsert_and_overlap_count_distinct_sites(clean_test_parcel, clean_test_natura):
    """
    Also guards the schema: get_natura_overlap() and the Natura upsert both
    depend on nature_features.source_identifier and its unique index, which
    were once missing from the migrations while a hand-edited dev database
    still had them.
    """

    property_id = clean_test_parcel

    with get_engine().begin() as connection:
        connection.execute(
            text("""
                INSERT INTO core.parcels (property_id, municipality_code, area_m2, source_name, geom)
                VALUES (:property_id, '999', 10000, 'test', ST_GeomFromText(:wkt, 3067))
                """),
            {"property_id": property_id, "wkt": FAR_PARCEL.wkt},
        )

    # One site that is both SAC and SPA (same site code), covering the parcel.
    natura = gpd.GeoDataFrame(
        {
            "source_name": [clean_test_natura, clean_test_natura],
            "feature_type": ["natura", "natura"],
            "feature_subtype": ["SAC", "SPA"],
            "name": ["Test site", "Test site"],
            "legal_status": ["Natura 2000", "Natura 2000"],
            "source_identifier": ["FI9999999", "FI9999999"],
        },
        geometry=[FAR_PARCEL, FAR_PARCEL],
        crs="EPSG:3067",
    )
    conflict_columns = ["source_name", "feature_subtype", "source_identifier"]

    # Writing the same data twice must update in place, not duplicate.
    upsert_gdf_to_postgis(natura, table="nature_features", conflict_columns=conflict_columns)
    upsert_gdf_to_postgis(natura, table="nature_features", conflict_columns=conflict_columns)

    with get_engine().connect() as connection:
        row_count = connection.execute(
            text("SELECT COUNT(*) FROM core.nature_features WHERE source_name = :source_name"),
            {"source_name": clean_test_natura},
        ).scalar()
    assert row_count == 2

    result = get_natura_overlap(property_id)

    assert result["natura_site_count"] == 1
    # The SAC and SPA rows share one 1 ha geometry: it must count once, not twice.
    assert result["natura_overlap_ha"] == pytest.approx(1.0)
