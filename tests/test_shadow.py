import math

import numpy as np
import pytest

from sunwalk.shadow import Grid, in_shade, shade_raster


def box_scene(height=30.0, size=20, n=400):
    """Flat ground at z=0 and one `size` x `size` m box `height` m tall at the centre, 1 m grid."""
    dsm = np.zeros((n, n))
    c = n // 2
    dsm[c - size // 2:c + size // 2, c - size // 2:c + size // 2] = height
    # grid spans x in [0, n), y in [0, n); box spans x,y in [190, 210)
    return Grid(dsm, 0.0, float(n), 1.0), Grid(np.zeros((n, n)), 0.0, float(n), 1.0)


@pytest.mark.parametrize("step", [0.5, 1.0])
def test_box_shadow_length_west_sun(step):
    dsm, dtm = box_scene()
    alt, az = 30.0, 270.0  # sun in the west -> shadow to the east
    L = (30.0 - 1.5) / math.tan(math.radians(alt))  # 49.36 m from the east face
    east_face = 210.0
    d = np.arange(0.5, 100, 1.0)
    xs, ys = east_face + d, np.full_like(d, 200.0)
    sh = in_shade(dsm, xs, ys, np.zeros_like(d), az, alt, step=step)
    assert sh[d < L - 1.5].all()
    assert not sh[d > L + 1.5].any()
    # nothing to the west, north or south of the box
    side = np.array([[150, 200], [200, 260], [200, 140], [250, 260], [250, 140]], float)
    assert not in_shade(dsm, side[:, 0], side[:, 1], np.zeros(5), az, alt, step=step).any()


def test_box_shadow_direction_southwest_sun():
    dsm, dtm = box_scene()
    alt, az = 20.0, 225.0  # sun SW -> shadow toward NE
    m = shade_raster(dsm, dtm, az, alt)
    m[190:210, 190:210] = False  # ignore the roof itself
    rows, cols = np.nonzero(m)
    ys = 400 - (rows + 0.5)
    xs = cols + 0.5
    # shadow centroid lies NE of the box centre (200, 200), along the 45 deg diagonal
    cx, cy = xs.mean() - 200, ys.mean() - 200
    assert cx > 10 and cy > 10
    assert abs(math.degrees(math.atan2(cx, cy)) - 45) < 3
    # tip of the shadow: (30-1.5)/tan(20) = 78.3 m beyond the NE corner, along the diagonal
    L = 28.5 / math.tan(math.radians(20))
    far = np.hypot(xs - 210, ys - 210).max()
    assert abs(far - L) < 3


def test_low_sun_is_shade_everywhere():
    dsm, dtm = box_scene()
    assert in_shade(dsm, [10.0], [10.0], [0.0], 240.0, 0.4).all()
    assert not in_shade(dsm, [10.0], [10.0], [0.0], 240.0, 0.6).any()


def test_max_distance_cap():
    # a 30 m wall 900 m away (beyond 800 m) must not shade
    n = 1200
    dsm = np.zeros((10, n)); dsm[:, 5] = 30.0
    g = Grid(dsm, 0.0, 10.0, 1.0)
    near = in_shade(g, [5.5 + 700.0], [5.0], [0.0], 270.0, 2.0)
    far = in_shade(g, [5.5 + 900.0], [5.0], [0.0], 270.0, 1.0)
    assert near.all() and not far.any()


def test_canopy_transmittance():
    from sunwalk.shadow import sun_transmittance
    n = 300
    ground = np.zeros((n, n))
    bld = ground.copy()
    full = ground.copy()
    full[140:160, 100:110] = 12.0   # a tree crown west of the test points
    bld[140:160, 20:30] = 30.0      # a building further west, only shading the southern points
    gb, gf = Grid(bld, 0.0, float(n), 1.0), Grid(full, 0.0, float(n), 1.0)
    pts_x = np.array([115.0, 115.0, 250.0])
    pts_y = np.array([150.0, 200.0, 150.0])  # behind tree; open; behind tree+building (far)
    alt, az = 10.0, 270.0
    t = sun_transmittance(gb, gf, pts_x, pts_y, np.zeros(3), az, alt, canopy_t=0.6)
    assert abs(t[0] - 0.6) < 1e-9
    assert t[1] == 1.0
    # strict rule (canopy_t = 0) matches in_shade on the full DSM
    t0 = sun_transmittance(gb, gf, pts_x, pts_y, np.zeros(3), az, alt, canopy_t=0.0)
    s = in_shade(gf, pts_x, pts_y, np.zeros(3), az, alt)
    assert ((t0 == 0) == s).all()
