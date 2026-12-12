# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene settings. Stored on the Scene so they save with the .blend."""

import math

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from . import engine


def tag_redraw(_self=None, _context=None):
    """Push the settings to every 3D view now and redraw them."""
    wm = bpy.context.window_manager
    if wm is None:
        return
    from . import draw
    try:
        draw.sync_views()
    except Exception as ex:  # noqa: BLE001 - the draw callback retries and reports
        print("Crosscut: sync failed:", ex)
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _start_offset(s):
    """Where a newly chosen plane starts: through an Empty used as the plane,
    else in the middle of the scrub range."""
    if s.orientation == 'OBJECT' and s.plane_object is not None and s.plane_object.type == 'EMPTY':
        return 0.0
    return engine.center_offset(s)


def _orientation_changed(self, context):
    if self.orientation == 'OBJECT' and not engine.is_shown(bpy.context, self.plane_object):
        # none chosen, or the old one is hidden or gone: don't stay stuck on it
        self.plane_object = engine.obvious_plane_object(bpy.context)
    # a position along the old axis means nothing along the new one: start afresh
    self.offset = _start_offset(self)
    tag_redraw(self, context)


def _plane_object_changed(self, context):
    self.offset = _start_offset(self)
    tag_redraw(self, context)


def _object_axis_changed(self, context):
    if self.orientation == 'OBJECT':
        self.offset = _start_offset(self)
    tag_redraw(self, context)


def _get_position(self):
    lo, hi = engine.scrub_range(self)
    if hi - lo <= 1e-12:
        return 0.5
    c = engine.plane_coordinate(self)
    if c is None:
        return 0.5
    return min(1.0, max(0.0, (c - lo) / (hi - lo)))


def _set_position(self, value):
    lo, hi = engine.scrub_range(self)
    if hi - lo <= 1e-12:
        return
    base = engine.plane_base(self)
    if base is None:
        return
    self.offset = lo + value * (hi - lo) - base


def _get_layer(self):
    lo, _hi = engine.scrub_range(self)
    c = engine.plane_coordinate(self)
    if c is None:
        return 0
    return min(max(int(round((c - lo) / max(self.layer_thickness, 1e-9))), 0), engine.layer_count(self))


def _set_layer(self, value):
    lo, _hi = engine.scrub_range(self)
    base = engine.plane_base(self)
    if base is None:
        return
    k = min(max(int(value), 0), engine.layer_count(self))
    self.offset = lo + k * self.layer_thickness - base


def _cap_style_changed(self, context):
    if self.cap_style == 'PRINT':
        # the layers of the printer Bucket Builder is set up for, or the 5600's
        self.layer_thickness = engine.printer_layer(context.scene)[0]
    else:
        self.fill_before_print = self.cap_style
    tag_redraw(self, context)


def _clip_view(index):
    """A wall pair of the current view's clipping region: (rv3d, axis, centre, half), or None."""
    rv3d = engine.view_rv3d(bpy.context)
    if rv3d is None or not rv3d.use_clip_planes:
        return None
    axes = engine.clip_axes(rv3d)
    return (rv3d, *axes[index]) if index < len(axes) else None


def _clip_position_get(index):
    def get(self):
        v = _clip_view(index)
        return 0.0 if v is None else v[2]
    return get


def _clip_position_set(index):
    def set_(self, value):
        v = _clip_view(index)
        if v is not None:
            engine.shift_clip(v[0], v[1], value - v[2])
            from . import draw
            draw.request_tint_removal(v[0])  # the box Blender tints can't follow
            tag_redraw()
    return set_


def _clip_scrub_get(index):
    def get(self):
        v = _clip_view(index)
        if v is None:
            return 0.5
        lo, hi = engine.clip_range(self, v[1], v[3])
        return min(1.0, max(0.0, (v[2] - lo) / (hi - lo))) if hi - lo > 1e-12 else 0.5
    return get


def _clip_scrub_set(index):
    def set_(self, value):
        v = _clip_view(index)
        if v is not None:
            lo, hi = engine.clip_range(self, v[1], v[3])
            if hi - lo > 1e-12:
                _clip_position_set(index)(self, lo + value * (hi - lo))
    return set_


MODES = [
    ('OFF', "Off", "No Crosscut plane (a clipping region still gets filled cut faces unless Backfaces is chosen)", 'X', 0),
    ('SECTION', "Section", "Clip the view with a plane and keep one side (half section)", 'MOD_BOOLEAN', 1),
    ('SLICE', "Slice", "Show only a slice: the cross-section itself, or a slab of the given thickness", 'ALIGN_JUSTIFY', 2),
]

ORIENTATIONS = [
    ('X', "X", "Plane normal along world X"),
    ('Y', "Y", "Plane normal along world Y"),
    ('Z', "Z", "Plane normal along world Z"),
    ('OBJECT', "Object", "Align to an object: one of its local axes (Z unless you pick another) is the normal, "
                         "through its origin. It follows the object when you move or rotate it. Picked "
                         "automatically: the only visible Empty, else the selected object, else the only object"),
    ('VIEW', "View", "Plane facing the view as it was when chosen. It stays put when you orbit"),
]

CAP_STYLES = [
    ('BACKFACES', "Backfaces", "No fill: see the inside of the part, like a plain clipping region "
                               "(a zero-thickness slice still shows its outline)"),
    ('SOLID', "Solid", "Fill the cut faces with a flat colour so solid material reads as solid"),
    ('HATCH', "Hatched", "Fill the cut faces and add section hatching"),
    ('PRINT', "Print", "Print Preview: the build as it looks inside a powder-bed printer. Powder fills the bed up "
                       "to the plane and each part's cut face is the fused, inked layer. For Section and Slice; "
                       "the bed is the Scrub Range object, or the targets' bounds"),
]


class CrosscutSettings(bpy.types.PropertyGroup):
    mode: EnumProperty(name="Mode", items=MODES, default='OFF', update=tag_redraw)
    last_mode: StringProperty(default='SECTION', options={'HIDDEN'})
    api_record: StringProperty(options={'HIDDEN'},
                               description="Which add-on set the section showing, and the settings to put back")

    orientation: EnumProperty(name="Orientation", items=ORIENTATIONS, default='Z', update=_orientation_changed)
    view_normal: FloatVectorProperty(size=3, default=(0.0, 0.0, 1.0), options={'HIDDEN'}, update=tag_redraw)
    view_base: FloatProperty(options={'HIDDEN'}, update=tag_redraw)
    placed: BoolProperty(default=False, options={'HIDDEN'},
                         description="The plane has been positioned once (first use starts it in the middle)")
    plane_object: PointerProperty(
        name="Plane Object", type=bpy.types.Object, update=_plane_object_changed,
        description="Object whose local axis defines the section plane (nothing is clipped until one is chosen)",
    )
    object_axis: EnumProperty(
        name="Local Axis", default='Z', update=_object_axis_changed,
        items=[
            ('X', "X", "Plane normal along the object's local X"),
            ('Y', "Y", "Plane normal along the object's local Y"),
            ('Z', "Z", "Plane normal along the object's local Z"),
        ],
    )
    offset: FloatProperty(
        name="Position", subtype='DISTANCE', unit='LENGTH', precision=3, step=10,
        description="Plane position along its normal. For X/Y/Z this is the world coordinate; "
                    "for an Object plane it is measured from the object's origin, for a View "
                    "plane from where it was placed",
        update=tag_redraw,
    )
    position: FloatProperty(
        name="Scrub", subtype='FACTOR', min=0.0, max=1.0, precision=3,
        description="Drag to sweep the plane across the scrub range",
        get=_get_position, set=_set_position,
    )
    clip_scrub_1: FloatProperty(
        name="Scrub", subtype='FACTOR', min=0.0, max=1.0, precision=3,
        description="Slide the clipping region along this axis, through the parts. Its size stays the same",
        get=_clip_scrub_get(0), set=_clip_scrub_set(0),
    )
    clip_scrub_2: FloatProperty(
        name="Scrub", subtype='FACTOR', min=0.0, max=1.0, precision=3,
        description="Slide the clipping region along this axis, through the parts. Its size stays the same",
        get=_clip_scrub_get(1), set=_clip_scrub_set(1),
    )
    clip_position_1: FloatProperty(
        name="Position", subtype='DISTANCE', unit='LENGTH', precision=3, step=10,
        description="Where the middle of the clipping region is along this axis",
        get=_clip_position_get(0), set=_clip_position_set(0),
    )
    clip_position_2: FloatProperty(
        name="Position", subtype='DISTANCE', unit='LENGTH', precision=3, step=10,
        description="Where the middle of the clipping region is along this axis",
        get=_clip_position_get(1), set=_clip_position_set(1),
    )
    measure_color: FloatVectorProperty(
        name="Local Color", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.50, 0.82, 1.0),
        description="Colour of the local width's line and length", update=tag_redraw,
    )
    measure_max_color: FloatVectorProperty(
        name="Max Color", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(1.0, 0.68, 0.28),
        description="Colour of the max width's line and length", update=tag_redraw,
    )
    measure_max: BoolProperty(
        name="Overlap Max", default=True, update=tag_redraw,
        description="Over an overlap, also show its greatest width anywhere, which can be away from the mouse",
    )
    measure_section_max: BoolProperty(
        name="Section Max", default=False, update=tag_redraw,
        description="Over a single part, also show its section's greatest thickness, which can be away from the mouse",
    )
    measure_keep: BoolProperty(
        name="Keep Pinned Lines", default=False, update=tag_redraw,
        description="Pinned lines survive Esc, and only the Clear button removes them",
    )
    measure_ignore_overlaps: BoolProperty(
        name="Ignore Overlaps", default=False, update=tag_redraw,
        description="Measure one part's own thickness, ignoring other parts' edges inside it",
    )
    measure_text_size: IntProperty(
        name="Text Size", min=8, max=48, default=14, update=tag_redraw,
        description="Size of Measure's lengths in pixels, when hatching is in Screen space",
    )
    measure_text_height: FloatProperty(
        name="Text Size", subtype='DISTANCE', unit='LENGTH', min=1e-3, default=2.0, precision=2, update=tag_redraw,
        description="Size of Measure's lengths in scene units, when hatching is in Model space: "
                    "they scale with the view, as the hatching does",
    )
    measure_local: BoolProperty(
        name="Local Width", default=True, update=tag_redraw,
        description="Show the width right where the mouse is: of a part's section, or of an overlap",
    )
    # which of the panel's sections are open
    ui_cut_faces: BoolProperty(name="Appearance", default=False, options={'HIDDEN'})
    ui_parts: BoolProperty(name="Parts", default=False, options={'HIDDEN'})
    ui_color: BoolProperty(name="Color", default=False, options={'HIDDEN'})
    ui_hatching: BoolProperty(name="Lines", default=False, options={'HIDDEN'})
    ui_overlaps: BoolProperty(name="Overlaps", default=False, options={'HIDDEN'})
    ui_print_preview: BoolProperty(name="Print Preview", default=False, options={'HIDDEN'})
    ui_plane: BoolProperty(name="Clipping Plane", default=False, options={'HIDDEN'})
    ui_measure: BoolProperty(name="Measure", default=False, options={'HIDDEN'})
    scrub_distance: BoolProperty(
        name="Scrub by Distance", default=False,
        description="Show the plane position as a distance instead of a 0-1 slider across the range",
    )
    flip: BoolProperty(name="Flip", description="Keep the other side of the plane", update=tag_redraw)
    thickness: FloatProperty(
        name="Slice Thickness", subtype='DISTANCE', unit='LENGTH', min=0.0, default=0.0, precision=3,
        description="Slab thickness for Slice mode, centred on the plane. 0 shows only the cross-section",
        update=tag_redraw,
    )
    step: FloatProperty(
        name="Step", subtype='DISTANCE', unit='LENGTH', min=1e-6, default=0.08, precision=3,
        description="Distance moved by the step buttons and Shift+Alt+Wheel "
                    "(0.08 = one MJF layer when 1 unit = 1 mm)",
    )

    cap_style: EnumProperty(name="Fill", items=CAP_STYLES, default='HATCH', update=_cap_style_changed)
    fill_before_print: StringProperty(default='HATCH', options={'HIDDEN'})
    last_cap_style: StringProperty(default='HATCH', options={'HIDDEN'})

    targets: EnumProperty(
        name="Fill", default='VISIBLE', update=tag_redraw,
        description="Which objects' cut faces get filled",
        items=[
            ('VISIBLE', "Visible Objects", "Fill the cut faces of every visible solid object"),
            ('SELECTED', "Selected Objects", "Fill only selected objects' cut faces (everything is still clipped)"),
            ('COLLECTION', "Collection", "Fill only the cut faces of objects in a collection"),
        ],
    )
    target_collection: PointerProperty(name="Collection", type=bpy.types.Collection, update=tag_redraw)

    color_source: EnumProperty(
        name="Colors", default='AUTO', update=tag_redraw,
        items=[
            ('AUTO', "Auto", "Follow the Solid shading colour (Object, Material or Random); white or grey parts get "
                             "the Fill Color so the cut face stands out; other shading colours use a per-object palette"),
            ('OBJECT', "Object", "Object viewport display colour"),
            ('MATERIAL', "Material", "First material's viewport display colour"),
            ('PALETTE', "Palette", "Distinct colour per object"),
            ('SINGLE', "Single", "One colour for every cut face"),
        ],
    )
    single_color: FloatVectorProperty(
        name="Fill Color", description="Fill colour for Single, and for white or grey parts in Auto", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0,
        default=(0.29, 0.47, 0.25), update=tag_redraw,
    )
    hatch_space: EnumProperty(
        name="Hatch Space", default='MODEL', update=tag_redraw,
        items=[
            ('SCREEN', "Screen", "Constant line spacing in pixels at any zoom"),
            ('MODEL', "Model", "Line spacing in scene units, locked to the part"),
        ],
    )
    hatch_pitch_px: FloatProperty(name="Spacing", min=3.0, max=96.0, default=10.0, precision=1,
                                  description="Hatch spacing in pixels", update=tag_redraw)
    hatch_pitch: FloatProperty(name="Spacing", subtype='DISTANCE', unit='LENGTH', min=1e-4, default=0.5,
                               precision=3, description="Hatch spacing in scene units, for cut faces and the overlap highlight", update=tag_redraw)
    hatch_angle: FloatProperty(name="Angle", subtype='ANGLE', default=math.radians(45.0), update=tag_redraw)
    hatch_width: FloatProperty(name="Line Width", subtype='FACTOR', min=0.05, max=0.9, default=0.3,
                               description="Hatch line width as a fraction of the spacing, for cut faces and the overlap highlight", update=tag_redraw)
    hatch_scale: FloatProperty(
        name="Scale with Part", subtype='FACTOR', min=0.0, max=1.0, default=0.5, update=tag_redraw,
        description="How much the spacing follows each part's size. The Spacing above is for a 50 unit part. "
                    "At 0 every part gets the same; at 1 a part twice the size gets twice the spacing",
    )
    fill_saturation: FloatProperty(
        name="Saturation", subtype='FACTOR', min=0.0, max=1.0, default=0.75, update=tag_redraw,
        description="Grays out colors that come from the parts (Auto, Object, Material, Palette). 0 is gray",
    )
    fill_brightness: FloatProperty(
        name="Brightness", subtype='FACTOR', min=0.0, max=1.0, default=0.5, update=tag_redraw,
        description="Darkens colors that come from the parts, so an unlit cut face sits with the shaded surfaces around it",
    )
    fill_opacity: FloatProperty(
        name="Fill Opacity", subtype='FACTOR', min=0.0, max=1.0, default=1.0, update=tag_redraw,
        description="Opacity of every filled cut face",
    )
    hatch_vary: BoolProperty(
        name="Vary per Object", default=True, update=tag_redraw,
        description="Alternate hatch direction, then spacing, between objects (ISO 128-50 style) "
                    "so touching or overlapping sections stay distinguishable",
    )
    outline: BoolProperty(name="Outline", default=True, update=tag_redraw,
                          description="Draw the outline of each cut face")
    outline_width: FloatProperty(name="Width", min=0.5, max=6.0, default=1.5, update=tag_redraw)
    open_opacity: FloatProperty(
        name="Open Part Opacity", subtype='FACTOR', min=0.0, max=1.0, default=0.5, update=tag_redraw,
        description="Fill opacity for parts with holes in their mesh: their cut faces may not show real "
                    "material, so they shouldn't read as solid",
    )
    overlap_style: EnumProperty(
        name="Overlaps", default='HIGHLIGHT', update=tag_redraw,
        items=[
            ('BLEND', "Blend", "Overlapping cut faces mix their colours equally"),
            ('STRIPES', "Stripes", "Overlapping cut faces share the area in stripes, one per part"),
            ('HIGHLIGHT', "Highlight", "Mark where parts overlap, in the color and style below"),
        ],
    )
    stripe_width: FloatProperty(name="Stripe Width", subtype='DISTANCE', unit='LENGTH', min=1e-4, default=1.0,
                                precision=3, description="Width of each overlap stripe in scene units",
                                update=tag_redraw)
    stripe_width_px: FloatProperty(name="Stripe Width", min=2.0, max=200.0, default=12.0, precision=1,
                                   description="Width of each overlap stripe in pixels", update=tag_redraw)
    interference_style: EnumProperty(
        name="Style", default='CROSS', update=tag_redraw,
        items=[
            ('SOLID', "Solid", "Flat fill"),
            ('HATCH', "Hatched", "Fill with single hatching"),
            ('CROSS', "Cross", "Fill with cross-hatching"),
        ],
    )
    interference_color: FloatVectorProperty(
        name="Color", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.86, 0.10, 0.08),
        description="Fill colour of overlapping areas", update=tag_redraw,
    )
    interference_line_color: FloatVectorProperty(
        name="Line Color", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(1.0, 0.85, 0.80),
        description="Hatch line colour of overlapping areas", update=tag_redraw,
    )
    interference_opacity: FloatProperty(
        name="Opacity", subtype='FACTOR', min=0.0, max=1.0, default=1.0, update=tag_redraw,
        description="Fill opacity: below 1 the overlapping cut faces show through, blended",
    )
    plane_display: EnumProperty(
        name="Plane", default='TINT', update=tag_redraw,
        items=[
            ('NONE', "None", "Don't draw the plane"),
            ('FRAME', "Frame", "Outline the plane around the targets"),
            ('TINT', "Tint", "Outline the plane and tint it"),
            ('HATCH', "Hatched", "Outline the plane, tint it and add light hatching"),
        ],
    )
    plane_color: FloatVectorProperty(
        name="Color", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(1.0, 0.75, 0.2),
        description="Colour of the plane frame and tint", update=tag_redraw,
    )
    plane_color_2: FloatVectorProperty(
        name="Second Plane", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.25, 0.65, 1.0),
        description="Colour of the second plane of a Slice slab, so the two read apart", update=tag_redraw,
    )
    plane_opacity: FloatProperty(
        name="Opacity", subtype='FACTOR', min=0.0, max=1.0, soft_max=0.1, default=0.03, update=tag_redraw,
        description="Tint opacity (the slider goes to 0.1; type a value up to 1)",
    )

    range_source: EnumProperty(
        name="Scrub Range", default='TARGETS', update=tag_redraw,
        items=[
            ('TARGETS', "Fill Targets", "Scrub across the bounds of the objects getting filled"),
            ('OBJECT', "Object", "Scrub across an object's bounds (e.g. a build volume). "
                                 "The object is excluded from capping"),
        ],
    )
    range_object: PointerProperty(name="Range Object", type=bpy.types.Object, update=tag_redraw)

    @property
    def print_preview(self):
        """Print Preview is the fourth fill style (D-056); kept as a flag for the code and tests that ask."""
        return self.cap_style == 'PRINT'

    @print_preview.setter
    def print_preview(self, on):
        if on:
            self.cap_style = 'PRINT'
        elif self.cap_style == 'PRINT':
            back = self.fill_before_print
            self.cap_style = back if back in {'BACKFACES', 'SOLID', 'HATCH'} else 'HATCH'

    layer_thickness: FloatProperty(
        name="Layer Thickness", subtype='DISTANCE', unit='LENGTH', min=1e-4, default=0.09, precision=3,
        description="Height of one printed layer: what Print Preview's Layer slider and step buttons count. "
                    "Set from Bucket Builder's printer when Print Preview is turned on (the MJF 5600's 0.09 mm "
                    "without it)",
        update=tag_redraw,
    )
    print_layer: IntProperty(
        name="Layer", min=0,
        description="Which layer the build is up to, counted from the bottom of the scrub range",
        get=_get_layer, set=_set_layer,
    )
    print_profile: EnumProperty(
        name="Printer", default='MJF_5600', update=tag_redraw,
        description="What a fused layer looks like",
        items=[
            ('MJF_5600', "MJF 5600", "A plain fused cross-section"),
            ('MJF_580', "MJF 580", "A fused cross-section whose edge carries the part's surface color"),
            ('FDM', "FDM", "Not built yet: draws as the MJF 5600 for now"),
        ],
    )
    color_depth: FloatProperty(
        name="Color Depth", subtype='DISTANCE', unit='LENGTH', min=0.0, default=0.1, update=tag_redraw,
        description="How far the surface color reaches in from the part's edge. Never drawn thinner than "
                    "2 pixels, so it still shows zoomed out",
    )
    powder_color: FloatVectorProperty(
        name="Powder", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.93, 0.92, 0.89),
        description="Colour of the unfused powder", update=tag_redraw,
    )
    fused_color: FloatVectorProperty(
        name="Fused", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.09, 0.09, 0.10),
        description="Colour of the fused (inked) cross-sections", update=tag_redraw,
    )
    powder_grain: FloatProperty(
        name="Grain", subtype='FACTOR', min=0.0, max=1.0, default=0.4, update=tag_redraw,
        description="Speckle in the powder, so the bed reads as powder rather than a flat surface",
    )
    bed_margin: FloatProperty(
        name="Bed Margin", subtype='DISTANCE', unit='LENGTH', min=0.0, default=5.0, update=tag_redraw,
        description="Powder around the targets on every side but the bottom, when there is no Scrub Range object",
    )


def register():
    bpy.utils.register_class(CrosscutSettings)
    bpy.types.Scene.crosscut = PointerProperty(type=CrosscutSettings)


def unregister():
    del bpy.types.Scene.crosscut
    bpy.utils.unregister_class(CrosscutSettings)
