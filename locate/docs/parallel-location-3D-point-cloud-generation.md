# 3D Point Cloud Generation — Phase 4 Design

This document describes Phase 4 of the parallel LED location pipeline: computing
3D world positions from multi-camera 2D observations using generalized projection
triangulation and cable-length interpolation.

---

## Overview

Phase 4 takes the voted 2D LED positions from all camera angles (Phase 3 output)
and produces a 3D point cloud (`led_positions.csv`). It has two stages:

1. **Generalized Projection Triangulation** — combine observations from cameras at
   arbitrary angles into world (X, Y, Z) positions using weighted least squares.
2. **Cable-Length Interpolation** — fill missing or weakly-resolved coordinates
   using the physical constraint that consecutive LEDs on a strip are connected
   by short cables.

---

## Stage 1: Generalized Projection Triangulation

### The Camera Model

Each camera is positioned at some angle θ around the tree and observes LEDs as a
2D image. Phase 3 converts pixel positions into millimetre estimates:

- **`x_mm`** — horizontal offset from image centre (positive = rightward in image)
- **`y_mm`** — vertical height estimate

From the camera's viewpoint at angle θ, the horizontal offset `x_mm` is the
projection of the LED's world (X, Y) position onto the camera's viewing direction.
This gives a linear equation:

$$x_{\text{mm}} = X \cos\theta + Y \sin\theta$$

This generalises the previous cardinal-only approach. The old cardinal logic was
a special case:

| Camera Angle | cos θ | sin θ | Equation |
|-------------|-------|-------|----------|
| 0° | 1 | 0 | $x_{\text{mm}} = X$ |
| 90° | 0 | 1 | $x_{\text{mm}} = Y$ |
| 180° | −1 | 0 | $x_{\text{mm}} = -X$ |
| 270° | 0 | −1 | $x_{\text{mm}} = -Y$ |

Cameras at non-cardinal angles (e.g. 45°, 150°, 310°) now contribute meaningful
constraints. A 45° camera gives $x_{\text{mm}} = \frac{\sqrt{2}}{2}X + \frac{\sqrt{2}}{2}Y$,
constraining a diagonal. A 150° camera gives $x_{\text{mm}} = -\frac{\sqrt{3}}{2}X + \frac{1}{2}Y$.

### Weighted Least-Squares Solution

With N cameras observing the same LED at angles $\theta_1, \dots, \theta_N$, the
system of equations is:

$$\mathbf{A} \begin{bmatrix} X \\ Y \end{bmatrix} = \mathbf{b}$$

Where:
- $A_i = [\cos\theta_i,\; \sin\theta_i]$
- $b_i = x_{\text{mm},i}$
- $w_i = \text{quality}_i$ (Phase 3 voted quality for that observation)

The solution is the weighted least-squares estimate:

$$(A^T W A)\;\hat{p} = A^T W b$$

where $W = \text{diag}(w_1, \dots, w_N)$.

For a single camera this is under-determined (one equation, two unknowns) — the
solution lies along the direction the camera measures, $(\cos\theta, \sin\theta)$,
and the perpendicular component is left at zero. Stage 2 fills that component
from neighbouring LEDs where it can.

**Z (height)** is computed separately as a quality-weighted average of `y_mm` from
all cameras — unchanged from the current approach.

### Geometric Strength (Condition Ratio)

Instead of the binary `axes_with_data` (0/1/2), geometric strength is measured
continuously from the 2×2 matrix $M = A^T W A$:

1. Compute eigenvalues $\lambda_1 \geq \lambda_2$
2. Condition ratio $\kappa = \lambda_2 / \lambda_1$

The condition ratio tells us how well both horizontal axes are constrained:

| κ value | Meaning |
|---------|---------|
| ≈ 1.0 | Excellent coverage — cameras spread around the tree |
| ≈ 0.3–0.7 | Adequate — some directional bias but both axes resolved |
| < 0.1 | Poorly conditioned — cameras are near-collinear, one axis is weak |
| 0.0 | Single camera or collinear cameras — only one direction known |

This drives the confidence formula:

```
confidence = 0.3 + 0.35 × κ + 0.35 × mean_quality
```

For backward compatibility, `axes_with_data` is derived from κ:
- κ > 0.1 → `axes_with_data = 2` (fully resolved)
- κ ≤ 0.1 but ≥ 1 camera → `axes_with_data = 1` (one axis only)

### Outlier Detection

With more than 2 cameras, the system is overdetermined and residuals become
meaningful. After the initial least-squares solve:

1. Compute per-camera residual: $r_i = |x_{\text{mm},i} - (X\cos\theta_i + Y\sin\theta_i)|$
2. Flag cameras where $r_i > k \cdot \text{median}(r)$ as outliers (e.g. $k = 3$)
3. Re-solve without outliers
4. Report `inliers` / `outliers` counts and `mean_residual_mm`

This populates the `mean_residual_mm`, `inliers`, and `outliers` fields in the
output CSV with real values (previously hardcoded to 0).

### Impact of Arbitrary Angles

For the `parallelTree` project with cameras at 0°, 45°, 90°, 150°, 180°, 270°, 310°:

- **Previous approach**: only 4 videos used (0°, 90°, 180°, 270°); cameras at 45°,
  150°, and 310° were discarded entirely.
- **New approach**: all videos contribute constraints. LEDs visible only from non-cardinal
  angles (e.g. seen at 45° and 150° but not from any cardinal) now get valid positions
  instead of being dropped.

The redundancy from additional cameras also improves outlier detection — a single
bad observation can be identified and excluded when 4+ cameras agree.

---

## Stage 2: Cable-Length Interpolation

After triangulation, the point cloud contains three categories of LED:

| Category | `axes_with_data` | Description |
|----------|-----------------|-------------|
| **Fully resolved** | 2 | Both X and Y well-constrained (κ > 0.1) |
| **One-axis** | 1 | Only one horizontal direction known |
| **Undetected** | 0 | Not decoded from any camera angle |

Cable-length interpolation uses the physical constraint that consecutive LEDs are
connected by short cables to fill in missing or weakly-resolved coordinates.

### The Physical Constraint

LEDs are physically wired in strips. Within a strip:
- Consecutive LED indices are connected by cables approximately **100mm long**.
- The 3D distance between LED N and LED N+1 is therefore at most ~100mm (with a small
  allowance for cable slack, say 120mm maximum).
- LED positions within a strip change smoothly — no sudden jumps in any coordinate.

This means: if LED 40 and LED 45 are both at known 3D positions, the intermediate LEDs
41–44 must all lie within 100mm of each other along the cable path, and a
reasonable estimate for each is linear interpolation between the two anchors.

### Strip Boundary Detection

Not all consecutive LED index pairs belong to the same physical strip. Where one strip
ends and another begins the two LEDs may be physically far apart. Interpolating across
a strip boundary would produce completely wrong positions.

Strip boundaries are **inferred from the data**:

- Take all pairs of consecutive detected LEDs (N, N+k) where both are fully resolved.
- Compute the implied **distance per index step**: `d3D(N, N+k) / k`.
- If this exceeds `strip_break_factor × max_cable_mm` (default 3 × 120mm = 360mm/step),
  a **strip break** is inferred between them.

### Interpolation Modes

| Mode | Flag | What it fills |
|------|------|---------------|
| Single-axis fill | `--interpolate-single-axis` (default: on) | Missing X or Y for one-axis LEDs |
| No-axis fill | `--interpolate-no-axis` (default: off) | All three coords for undetected LEDs |

For each gap between two fully-resolved anchors (L, R) in the same strip:

```
gap = R.led_index - L.led_index
for each LED index n in (L+1 .. R-1):
    t = (n - L.led_index) / gap      # 0..1
    q = lerp(L, R, t)                 # linear interpolation
```

For an undetected LED the position is `q`. For a one-axis LED, the component
along the direction its cameras measured is kept and only the perpendicular
component is taken from `q`. For a 0° camera that keeps X and fills Y; for a
45° camera it fills the component along the other diagonal.

### Confidence Degradation

Interpolated positions have reduced confidence, peaking at the midpoint of the gap:

```
confidence = base_confidence × (1 − α × sin(π × t))
```

where:
- `base_confidence` = average of the two anchor confidences
- `α` = degradation factor (default 0.5 — midpoint gets half the anchor confidence)
- `t` = fractional position in gap (0 at left anchor, 1 at right anchor)

### Maximum Gap Size

A configurable `--max-gap` (default 20 indices) limits how many consecutive
missing/one-axis LEDs can be filled in one span. This also limits damage from
undetected strip breaks.

### Future Enhancement: Regularized Solve for Weak LEDs

For LEDs where the triangulation condition ratio κ is poor, an optional enhancement
would add a soft constraint pulling the weak-axis component toward the cable-length
interpolation from neighbors:

$$\min_p \sum_i w_i (A_i \cdot p - b_i)^2 + \lambda_{\text{cable}} \| p - p_{\text{interp}} \|^2$$

where $p_{\text{interp}}$ is the position interpolated from the nearest fully-resolved
neighbors. The weight $\lambda_{\text{cable}}$ would be proportional to $1/\kappa$ (stronger
regularization when cameras are weaker) and inversely proportional to the interpolation
gap. This blends camera evidence with cable geometry in a single solve rather than
treating them as separate stages.

---

## Stage 3: Joint Solve

Stages 1 and 2 treat each LED on its own and each camera as a distant view at
exactly the configured angle. Stage 3 (`JointSolve.py`, on by default) starts
from their result and solves every LED position and every camera pose together:

1. **Cameras and shape.** Each video gets a pinhole camera: position (3),
   direction (3) and a focal length shared by all videos. Cameras and LEDs are
   solved together by sparse Levenberg–Marquardt on the pixel positions from
   Phase 3. Sightings more than a few pixels out are down-weighted.
2. **Size.** Images cannot tell a small tree close up from a large one further
   away. The result is scaled so the LEDs span the lowest
   `lowest_led_height_mm` to the highest `highest_led_height_mm` in the config.
   The configured camera heights keep the tree upright; the configured angles
   fix which way round it faces.
3. **Cable limit.** With the cameras fixed, the LEDs are re-solved with a
   penalty on any pair `i`, `j` on one strip further apart than
   `|i − j| × cable limit`. Grossly wrong sightings (wrong LED index) are
   ignored at this stage, so such an LED is placed by its neighbours.

An LED seen by one camera is placed along that camera's line of sight at the
depth its cable neighbours allow. Its `source` is `interpolated_axis`. An LED
whose every sighting was ignored has `source` `cable_outlier`.

The solved camera poses are written to `intermediate/ph4_cameras.json` and
printed next to the configured values; large differences mean the configured
angle or distance was wrong, which the solve has already corrected for.

| Argument | Default | Description |
|---|---|---|
| `--joint-solve` / `--no-joint-solve` | on | Run Stage 3 |
| `--cable-limit-mm` | `max_led_spacing_mm` in `config.json`, else 170 | Hard maximum distance between consecutive LEDs |
| `--pixel-scale` | 0.5 | Scale of Phase 3 pixels relative to the video; must match Phase 2's `--processing-scale` |

## Parameters

### Triangulation

| Parameter | Default | Purpose |
|-----------|---------|---------|
| `--min-quality` | 0.10 | Phase 3 quality threshold for inclusion |
| `--min-observations` | 1 | Minimum camera observations per LED |

### Cable-Length Interpolation

| Parameter | Default | Purpose |
|-----------|---------|---------|
| `--interpolate-single-axis` | enabled | Fill missing horizontal coord for one-axis LEDs |
| `--interpolate-no-axis` | disabled | Fill all coords for undetected LEDs |
| `--max-cable-mm` | 120.0 | Max cable length in mm between consecutive LEDs |
| `--strip-break-factor` | 3.0 | Multiplier for strip boundary detection |
| `--max-gap` | 20 | Max consecutive LEDs to interpolate in one span |
| `--interp-confidence-penalty` | 0.5 | Peak confidence reduction at gap midpoint |

---

## Output Format

The output `led_positions.csv` contains one row per LED:

| Column | Description |
|--------|-------------|
| `led_index` | LED index (0-based) |
| `x_mm`, `y_mm`, `z_mm` | World coordinates (mm) |
| `confidence` | Overall position confidence (0–1) |
| `n_cameras` | Number of cameras that observed this LED |
| `axes_with_data` | 2 = fully resolved, 1 = one axis only |
| `mean_quality` | Average Phase 3 quality of observations |
| `mean_residual_mm` | Mean residual from least-squares fit |
| `inliers` | Number of inlier camera observations |
| `outliers` | Number of outlier observations excluded |
| `source` | `observed`, `interpolated_axis`, or `interpolated_full` |
| `interp_gap` | Index gap to nearest anchor (0 for observed) |

---

## Limitations and Caveats

1. **Perspective projection is ignored.** The model assumes orthographic projection
   where `x_mm` is a linear function of world X and Y. For LEDs far from the
   camera-to-tree axis, perspective distortion introduces error. This is acceptable
   when camera distance is large relative to the tree diameter.

2. **Strip break detection is heuristic.** If two strips share a height band, the
   per-step distance check may not catch a boundary where both strips converge.
   The `--max-gap` limit is the safety net.

3. **Linear interpolation assumes straight cable paths.** In reality cables follow
   curves around the tree. For short gaps (1–3 LEDs) this is a minor error; for
   longer gaps it could place LEDs several centimetres off the actual cable path.

4. **Undetected LEDs are high-risk.** Using `--interpolate-no-axis` for LEDs with
   no camera evidence gives positions that are purely geometric estimates, suitable
   only for visual display purposes.

5. **One-axis LEDs with no nearby anchors stay on a plane through the trunk.**
   If there are no fully-resolved LEDs within `--max-gap` on both sides, the
   unmeasured component stays at zero. These rows keep `axes_with_data = 1`.

---

## Related Work

The triangulation approach is a standard weighted least-squares projection technique
used in multi-view geometry. The cable interpolation is similar to **LED strip
topology inference** used in commercial tree mapping tools, simplified here because
the index ordering is already known. A future enhancement would be fitting a smooth
3D spline through anchor positions within each strip rather than linear interpolation.
