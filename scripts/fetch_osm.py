"""Download the OSM walking network, buildings and street centrelines for the study area (cached in data/).

The walk network is OSMnx's "walk" filter plus shared-use cycleways where pedestrians aren't excluded
(the Dr. Paul Dudley White path along the Charles and the Esplanade paths are partly tagged
highway=cycleway). It is clipped to Boston + Brookline inside the bbox, so the Cambridge bank of the river
is left out (bridges end mid-river).
"""
import networkx as nx
import osmnx as ox
from shapely.geometry import box
from shapely.ops import unary_union

from sunwalk.config import BBOX, DATA

ox.settings.use_cache = True
ox.settings.cache_folder = str(DATA / "cache" / "osmnx")
ox.settings.requests_timeout = 600
ox.settings.useful_tags_way = list(ox.settings.useful_tags_way) + [
    "footway", "sidewalk", "sidewalk:both", "sidewalk:left", "sidewalk:right", "lanes", "width", "foot",
    "bicycle", "indoor", "level", "layer", "motorroad"]

TOWNS = ("Boston", "Brookline")

# Small margin so routes that start near the edge still have streets around them.
m = 0.002
bbox = (BBOX["west"] - m, BBOX["south"] - m, BBOX["east"] + m, BBOX["north"] + m)

WALK = ox._overpass._get_network_filter("walk")
CYCLE_SHARED = ('["highway"="cycleway"]["area"!~"yes"]["access"!~"private|no"]["foot"!~"no"]'
                '["service"!~"private"]')


def town_polygon():
    """Union of the Boston and Brookline municipal boundaries (OSM admin_level 8), cut to the bbox."""
    b = ox.features_from_bbox(bbox, tags={"boundary": "administrative", "admin_level": "8"})
    b = b[b.geometry.geom_type.isin(["Polygon", "MultiPolygon"]) & b["name"].isin(TOWNS)]
    print("town boundaries:", sorted(b["name"].unique()))
    assert set(b["name"]) == set(TOWNS), b["name"].unique()
    return unary_union(list(b.geometry)).intersection(box(*bbox)), b


def main():
    poly, towns = town_polygon()
    towns[["name", "geometry"]].reset_index(drop=True).to_file(DATA / "osm_towns.gpkg", driver="GPKG")

    G = ox.graph_from_polygon(poly, custom_filter=[WALK, CYCLE_SHARED], simplify=True, retain_all=True,
                              truncate_by_edge=True)
    G = G.subgraph(max(nx.weakly_connected_components(G), key=len)).copy()
    ox.save_graphml(G, DATA / "osm_walk.graphml")
    hw = {}
    for *_, d in G.edges(data=True):
        h = d.get("highway"); h = h if isinstance(h, str) else h[0]
        hw[h] = hw.get(h, 0) + 1
    print("walk graph:", len(G.nodes), "nodes", len(G.edges), "edges;", dict(sorted(hw.items(), key=lambda kv: -kv[1])))

    b = ox.features_from_bbox(bbox, tags={"building": True})
    keep = [c for c in ["building", "height", "building:levels", "name", "geometry"] if c in b.columns]
    b = b[keep]
    b = b[b.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].reset_index()
    b = b[["id", "geometry"] + [c for c in keep if c != "geometry"]]
    b.to_file(DATA / "osm_buildings.gpkg", driver="GPKG")
    print("buildings:", len(b))

    # Named street centrelines (incl. roads whose sidewalks are mapped separately and are therefore
    # missing from the walk graph). Used for labels and the street spot checks.
    D = ox.graph_from_bbox(bbox, network_type="drive", simplify=True, retain_all=True)
    de = ox.graph_to_gdfs(D, nodes=False).reset_index()
    de["name"] = de["name"].map(lambda v: v if isinstance(v, str) else (v[0] if isinstance(v, list) else None))
    de["highway"] = de["highway"].map(lambda v: v if isinstance(v, str) else v[0])
    de[["u", "v", "name", "highway", "geometry"]].to_file(DATA / "osm_streets.gpkg", driver="GPKG")
    print("street centrelines:", len(de))


if __name__ == "__main__":
    main()
