"""Download the OSM walking network and buildings for the study area (cached in data/)."""
import osmnx as ox
from sunwalk.config import BBOX, DATA

ox.settings.use_cache = True
ox.settings.cache_folder = str(DATA / "cache" / "osmnx")
ox.settings.useful_tags_way = list(ox.settings.useful_tags_way) + ["footway", "sidewalk", "lanes", "width"]

# Small margin so routes that start near the edge still have streets around them.
m = 0.002
bbox = (BBOX["west"] - m, BBOX["south"] - m, BBOX["east"] + m, BBOX["north"] + m)

G = ox.graph_from_bbox(bbox, network_type="walk", simplify=True, retain_all=False)
ox.save_graphml(G, DATA / "osm_walk.graphml")
print("walk graph:", len(G.nodes), "nodes", len(G.edges), "edges")

b = ox.features_from_bbox(bbox, tags={"building": True})
keep = [c for c in ["building", "height", "building:levels", "name", "geometry"] if c in b.columns]
b = b[keep]
b = b[b.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].reset_index()
b = b[["id", "geometry"] + [c for c in keep if c != "geometry"]]
b.to_file(DATA / "osm_buildings.gpkg", driver="GPKG")
print("buildings:", len(b))

# Named street centrelines (incl. roads whose sidewalks are mapped separately and are therefore
# missing from the walk graph). Used for labels and the north/south-side sanity checks.
D = ox.graph_from_bbox(bbox, network_type="drive", simplify=True, retain_all=True)
de = ox.graph_to_gdfs(D, nodes=False).reset_index()
de["name"] = de["name"].map(lambda v: v if isinstance(v, str) else (v[0] if isinstance(v, list) else None))
de["highway"] = de["highway"].map(lambda v: v if isinstance(v, str) else v[0])
de[["u", "v", "name", "highway", "geometry"]].to_file(DATA / "osm_streets.gpkg", driver="GPKG")
print("street centrelines:", len(de))
