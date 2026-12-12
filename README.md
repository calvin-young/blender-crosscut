# Crosscut

Live, non-destructive **section** and **slice** views for Blender's 3D viewport.

Blender's clipping region shows you the backfaces of whatever it clips. Crosscut
uses the same viewport clip planes and fills the **cut faces** (optionally hatched)
wherever the plane passes through solid material, so a clipped part reads as a solid
cross-section, the way section views work in CAD. One click switches back to the plain
backface look.

| Backfaces (plain clipping) | Hatched section | Slice |
|---|---|---|
| ![Backfaces](docs/images/screenshots/01_section_backfaces.png) | ![Hatched section](docs/images/screenshots/03_section_hatched.png) | ![Slice](docs/images/screenshots/04_slice_section_only.png) |

*Blender 5.2 screenshots made by [`tools/showcase.py`](tools/showcase.py). The look comes from
the maintainer's hand-made mock-ups in [docs/images/reference/](docs/images/reference/).*

## Features

- **Section** (keep one side) or **Slice** (only the cross-section, or a slab of any thickness).
- **Planes** along X, Y, Z, an object's local X, Y or Z (an Empty you move with G/R, or the part
  itself), or **View**: facing the view as it is when you click, and staying put when you orbit.
- **Fill**: Backfaces (native look), Solid, Hatched. It applies to Section, Slice and
  Blender's own clipping region alike; Backfaces turns filling off everywhere.
- **Scrub** the plane across the parts, or across any object's bounds (for example a build
  volume), as a 0-1 slider or as a distance. Step buttons and **Shift+Alt+Wheel** move it by a
  fixed step (default 0.08, one MJF layer at 1 unit = 1 mm); add Ctrl for 10 steps.
- **Several parts**: hatching alternates per part (ISO 128-50 style); where sections overlap,
  overlapping cut faces blend their colours, share the area in stripes, or get an adjustable
  highlight (red cross-hatching by default).
- **Plane display**: frame, tint or hatching, in colours you choose; a slab's two planes get
  different colours.
- **Inside-out parts** that the plane goes through are painted red, as Face Orientation would show them. **Open meshes** are named in the viewport readout whenever the plane goes through one, and their
  cut faces go translucent, since the fill may not be real material. Where the hole is on the plane,
  the warning turns red; gaps are closed so the fill still makes sense.
- **Scrub a clipping region**: slide it through the parts along either axis, without changing its size.
- **Measure**: hover over a cut face to see how wide it is right there, between any edges in the section. Click to
  adjust a line, ending on any edge, snapping square to the edges, and pin it, as many as you like.
- **Print Preview**: powder up to the plane and the fused layer on top, as inside a
  powder-bed printer. For the MJF 580, the layer's edge carries the part's surface color.
- **Select by cut face**: click a cut face to select its part, even in a zero-thickness slice.
- Colours follow the Solid shading colour (Object or Material); white or grey parts get the Fill
  Color (green by default) so the cut face stands out.
- **Fast and non-destructive**: the mesh/plane intersection is cached and only recomputed when
  the plane or the mesh changes; nothing is added to or changed in your meshes.

| Several parts with interference | Overlap as stripes | Scrub range from a build volume |
|---|---|---|
| ![Several parts](docs/images/screenshots/06_multibody_interference.png) | ![Stripes](docs/images/screenshots/11_multibody_stripes.png) | ![Range object](docs/images/screenshots/10_range_object_readout.png) |

| Slab with tinted planes | View plane, orbited after setting it | The panel |
|---|---|---|
| ![Slab](docs/images/screenshots/12_slab_tinted_planes.png) | ![View plane](docs/images/screenshots/13_view_plane_orbited.png) | ![Panel](docs/images/screenshots/20_sidebar_panel.png) |

## Install

Blender 4.2 or newer. Download `crosscut-<version>.zip` from
[Releases](https://github.com/calvin-young/blender-crosscut/releases), then in Blender:
Edit > Preferences > Get Extensions > (menu, top right) > Install from Disk.

## Use

Click the arrow beside Crosscut's button at the right of the 3D view's header, click **Section** or **Slice**, drag **Scrub**. The full
walk-through is in the [user guide](docs/USER_GUIDE.md).

| Where | What |
|---|---|
| **Shift+Alt+B** (3D View) | Pie: Section X / Y / Z, On/Off, Backfaces/Fill, Section/Slice, Flip, Section from View |
| Header button (right) | Toggle on/off, popover with Clip / Section / Slice, fill (Backfaces, Solid, Hatched, Print), plane, scrub, Measure, Settings |
| Edit > Preferences > Add-ons > Crosscut | Appearance, Clipping Plane, Measure, Print Preview (saved with the file) |
| **Shift+Alt+Wheel** | Step the plane (Ctrl for x10) while Crosscut is on |

Cut faces are filled in **Solid** shading; Wireframe is clipped but not filled, and Blender does not clip
Material Preview or Rendered views. Objects displayed as Wire or Bounds and the scrub range
object are never filled (the readout lists them), so a build-volume box does not fill the
whole section.

## How it works

1. The plane(s) go into the view's `RegionView3D.clip_planes`, exactly the planes Blender's clipping region uses, so
   everything (including selection) is clipped by Blender itself.
2. For each target, the evaluated mesh is intersected with the plane in numpy. Shared edges are
   evaluated in a canonical order, so the result is watertight even for unwelded STL-style
   meshes.
3. Each segment becomes a fan triangle from a common apex. Drawn into an offscreen mask with
   invert blending, a pixel flips each time it is covered and ends up lit exactly when it is
   inside the section (even-odd rule): holes and islands work without any triangulation or
   contour chaining.
4. A quad on the plane is drawn with the scene's depth buffer, keeping only lit mask pixels, and
   paints the fill and hatching. Further offscreens count overlaps, for blending, stripes and
   the interference highlight.

### Alternatives considered

| Approach | Pros | Cons |
|---|---|---|
| **Clip planes + GPU caps (Crosscut)** | Live, non-destructive, Solid mode, exact section, interference | Needs closed meshes for clean caps; Solid/Wireframe only |
| Backface tint shader (material override) | Very cheap | Material Preview only, relies on normals, cannot show overlap or a section-only slice |
| Live boolean / bisect modifiers | Real geometry, renders anywhere | Slow on dense meshes, modifies the object stack |
| CPU contour triangulation | Real cap mesh, exportable | Chaining and hole handling are fragile on messy meshes; slower to scrub |

## Status

**In development (0.26.0).** It's used on real work and still getting bug fixes and new features. 0.1.0 was written without access to Blender; since 0.2.0
every build is run and tested in Blender with an automated in-viewport test suite
([`tests/blender/`](tests/blender/run_viewport_tests.py)), and 0.3.0 to 0.9.0 followed the
maintainer's tests on real parts. Tested on Blender 4.2.23 LTS and 5.2.3 LTS (Linux, OpenGL;
5.2 also on Vulkan). Not yet tested on macOS or Windows. Changes are listed in
[CHANGELOG.md](CHANGELOG.md).

The project is developed almost entirely by an AI assistant (Claude) with minimal human code
review; the maintainer sets the direction, tests each build on real work and reviews the
behaviour and UI/UX. See [docs/PROMPT_STATS.md](docs/PROMPT_STATS.md) for how much human
steering went into it.

## Roadmap

Planned and open work is in the [open enhancement issues](https://github.com/calvin-young/blender-crosscut/issues?q=is%3Aopen+label%3Aenhancement). Longer-term direction: [docs/VISION.md](docs/VISION.md). Why things are built the way they are, and what was tried and dropped: [docs/DECISIONS.md](docs/DECISIONS.md).

## Contributing

See [AGENTS.md](AGENTS.md) for setup, tests and layout, [CONTRIBUTING.md](CONTRIBUTING.md) for
how to report bugs and send changes, and [docs/DECISIONS.md](docs/DECISIONS.md) for why things
are built this way. Bugs and plans are in [Issues](https://github.com/calvin-young/blender-crosscut/issues).

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).
