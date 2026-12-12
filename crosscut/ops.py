# SPDX-License-Identifier: GPL-3.0-or-later
"""Operators."""

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

from . import engine
from .props import tag_redraw


def _s(context):
    return context.scene.crosscut


def _center_offset(_context, s):
    return engine.center_offset(s)


def _face_viewer(context, s):
    """Flip the plane so the side towards the viewer is the one clipped away: a new
    section then shows its cut face instead of the unclipped outside of the part."""
    rv3d = context.region_data or engine.view_rv3d(context)
    f = engine.plane_frame(s)
    if rv3d is None or f is None or not hasattr(rv3d, "view_rotation"):
        return
    toward = np.array(rv3d.view_rotation @ Vector((0.0, 0.0, 1.0)))
    d = float(f[0] @ toward)
    if abs(d) > 0.05:  # leave it alone when looking along the plane
        s.flip = d < 0.0


def _switch_on(context, s, mode):
    """Turn Crosscut on from Off: the first time in the middle of the range,
    afterwards where it was left; clipping away the side facing the viewer."""
    if engine.plane_frame(s) is None and s.orientation != 'OBJECT':  # Object waits to be given one
        s.orientation = 'Z'
    s.mode = mode
    if not s.placed:
        s.offset = _center_offset(context, s)
        s.placed = True
    _face_viewer(context, s)
    s.last_mode = mode


class CROSSCUT_OT_set_mode(bpy.types.Operator):
    """Turn Section or Slice on, or off again when it is already on"""
    bl_idname = "crosscut.set_mode"
    bl_label = "Set Mode"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(items=[('SECTION', "Section", ""), ('SLICE', "Slice", "")], default='SECTION')

    @classmethod
    def description(cls, _context, props):
        if props.mode == 'SLICE':
            return ("Slice: show only the cross-section, or a slab of the given thickness. "
                    "Click again to turn it off")
        return "Section: clip the view with a plane and keep one side. Click again to turn it off"

    def execute(self, context):
        s = _s(context)
        if s.mode == self.mode:
            s.last_mode = s.mode
            s.mode = 'OFF'
        elif s.mode == 'OFF':
            _switch_on(context, s, self.mode)
        else:
            s.mode = self.mode
            s.last_mode = self.mode
        tag_redraw()
        return {'FINISHED'}


def _view_window_region(context):
    return engine.view3d(context)[1]


class CROSSCUT_OT_clip(bpy.types.Operator):
    """Blender's clipping region. Turns Section and Slice off and brings back the box they replaced, or
    lets you draw one in the viewport. When on, removes the box"""
    bl_idname = "crosscut.clip"
    bl_label = "Clip"

    @classmethod
    def poll(cls, context):
        return _view_window_region(context) is not None

    def invoke(self, context, _event):
        from . import draw
        s = _s(context)
        area, region, space = engine.view3d(context)
        rv3d = space.region_3d
        if space.shading.type not in {'SOLID', 'WIREFRAME'}:
            # Blender's own Alt+B refuses here too: say so, rather than fail in its operator
            self.report({'WARNING'}, "Clipping works in Solid and Wireframe shading only")
            return {'CANCELLED'}
        if s.mode != 'OFF':
            s.last_mode = s.mode
            s.mode = 'OFF'  # this releases the view, so the operator below starts a new box
        # Needs the viewport region: the button lives in the sidebar, the header or the Properties editor.
        with context.temp_override(area=area, region=region):
            if rv3d.use_clip_planes or not draw.restore_clip(context, rv3d):
                # Blender's operator toggles: removes a box, otherwise waits for one to be drawn.
                bpy.ops.view3d.clip_border('INVOKE_DEFAULT')
        tag_redraw()
        return {'FINISHED'}


def _status(context, text):
    """Blender's status bar, where modal tools put their hints. None gives it back."""
    ws = getattr(context, "workspace", None)
    if ws is not None:
        try:
            ws.status_text_set(text)
        except (AttributeError, RuntimeError, TypeError):
            pass


class CROSSCUT_OT_measure(bpy.types.Operator):
    """Measure on cut faces: hover to see how wide a cut face is at the mouse, between any edges in the
    section. Click a line to adjust and pin it: it ends on any edge and snaps square to the edges, unless
    you hold Ctrl. Click this again, or press Esc, to stop"""
    bl_idname = "crosscut.measure"
    bl_label = "Measure"
    swallow = False

    def invoke(self, context, _event):
        from . import draw
        if draw.measure_running():
            draw.measure_stop()  # the running modal sees this and ends
            tag_redraw()
            return {'FINISHED'}
        space = engine.view3d(context)[2]
        if space is not None and space.shading.type != 'SOLID':
            # cut faces are only filled in Solid shading: measuring anything else gives nonsense
            self.report({'WARNING'}, "Measure works on cut faces, in Solid shading only")
            return {'CANCELLED'}
        draw.measure_start()
        context.window_manager.modal_handler_add(self)
        _status(context, draw.measure_hint())
        tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        from . import draw
        if not draw.measure_running():
            _status(context, None)
            tag_redraw()
            return {'FINISHED'}
        if event.type == 'ESC' and event.value == 'PRESS':
            if draw.measure_cancel_anchor():
                _status(context, draw.measure_hint())
                tag_redraw()
                return {'RUNNING_MODAL'}
            draw.measure_stop()
            _status(context, None)
            tag_redraw()
            return {'FINISHED'}
        if event.type == 'LEFTMOUSE':
            if event.value == 'PRESS':
                self.swallow = draw.measure_click(context, event.mouse_x, event.mouse_y)
                _status(context, draw.measure_hint())
                return {'RUNNING_MODAL'} if self.swallow else {'PASS_THROUGH'}
            if self.swallow:  # the rest of a click we used, so it can't select anything
                return {'RUNNING_MODAL'}
        if event.type in {'MOUSEMOVE', 'LEFT_CTRL', 'RIGHT_CTRL'}:
            # pressing or letting go of Ctrl has to show without moving the mouse
            draw.measure_update(context, event.mouse_x, event.mouse_y, snap=not event.ctrl)
        return {'PASS_THROUGH'}


class CROSSCUT_OT_measure_clear(bpy.types.Operator):
    """Remove the pinned measuring lines"""
    bl_idname = "crosscut.measure_clear"
    bl_label = "Clear Pinned Lines"

    from_key: BoolProperty(default=False, options={'HIDDEN'}, description="Esc, which Keep Pinned Lines ignores")

    @classmethod
    def poll(cls, context):
        from . import draw
        return draw.measure_has_lines()

    def invoke(self, context, _event):
        from . import draw
        if self.from_key and _s(context).measure_keep:
            return {'PASS_THROUGH'}
        draw.measure_clear()
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_from_view(bpy.types.Operator):
    """Put the plane parallel to the view, through the middle of the targets. It stays put when
    you orbit. Click again to turn it off"""
    bl_idname = "crosscut.from_view"
    bl_label = "Plane from View"
    bl_options = {'REGISTER', 'UNDO'}

    toggle: BoolProperty(default=False, options={'HIDDEN'}, description="Turn off if it's already on")

    @classmethod
    def poll(cls, context):
        return engine.view_rv3d(context) is not None

    def execute(self, context):
        s = _s(context)
        if self.toggle and s.mode != 'OFF' and s.orientation == 'VIEW':
            s.last_mode = s.mode
            s.mode = 'OFF'
            tag_redraw()
            return {'FINISHED'}
        rv3d = engine.view_rv3d(context)
        # view-local +Z points at the viewer; Section keeps the side opposite
        # the normal, so the half nearest the viewer is the one cut away
        n = np.array(rv3d.view_rotation @ Vector((0.0, 0.0, 1.0)))
        n = n / np.linalg.norm(n)
        pts = engine.target_points(context, s)
        if len(pts):
            lo, hi = float((pts @ n).min()), float((pts @ n).max())
            base = 0.5 * (lo + hi)
        else:
            base = float(n @ np.array(context.scene.cursor.location))
        s.view_normal = n
        s.view_base = base
        s.orientation = 'VIEW'
        s.offset = 0.0
        s.flip = False
        s.placed = True
        if s.mode == 'OFF':
            s.mode = s.last_mode if s.last_mode in {'SECTION', 'SLICE'} else 'SECTION'
            s.last_mode = s.mode
        tag_redraw()
        return {'FINISHED'}


def _zero_slice(s):
    return s.mode == 'SLICE' and s.thickness <= 1e-9


class CROSSCUT_OT_select_section(bpy.types.Operator):
    """Click-select the part whose cut face is under the mouse. Blender picks by the clipped
    geometry behind the cut face, which can be another part (one with a hole there), and in a
    zero-thickness slice it can't pick anything at all (D-048)"""
    bl_idname = "crosscut.select_section"
    bl_label = "Select by Cut Face"
    bl_options = {'REGISTER', 'UNDO'}

    extend: BoolProperty(name="Extend", description="Toggle the part's selection instead of replacing it")

    @classmethod
    def poll(cls, context):
        sc = context.scene
        rv3d = context.region_data
        if sc is None or context.mode != 'OBJECT' or rv3d is None:
            return False
        s = sc.crosscut
        if s.cap_style == 'BACKFACES':
            return _zero_slice(s)  # the only cut face Backfaces still fills
        return s.mode != 'OFF' or bool(rv3d.use_clip_planes)

    def invoke(self, context, event):
        from bpy_extras import view3d_utils

        from . import draw
        s = _s(context)
        rv3d = context.region_data
        if getattr(context.space_data, "shading", None) is None or context.space_data.shading.type != 'SOLID':
            return {'PASS_THROUGH'}  # cut faces are only filled in Solid shading
        xy = (event.mouse_region_x, event.mouse_region_y)
        o = np.array(view3d_utils.region_2d_to_origin_3d(context.region, rv3d, xy))
        d = np.array(view3d_utils.region_2d_to_vector_3d(context.region, rv3d, xy))
        hits = []
        for ci, (plane, bounds) in enumerate(draw._caps_for(s, rv3d)):
            plane = np.asarray(plane, dtype=np.float64)
            facing = float(plane[:3] @ d)
            # only a cut face seen from its clipped side is in front of everything there; one seen
            # from behind lies beyond kept geometry (a slab's far plane). A zero slice clips both sides
            if abs(facing) < 1e-12 or (facing < 0.0 and not _zero_slice(s)):
                continue
            t = -(float(plane[:3] @ o) + float(plane[3])) / facing
            if rv3d.is_perspective and t < 0.0:
                continue
            p = o + d * t
            if all(float(np.asarray(b)[:3] @ p) + float(np.asarray(b)[3]) >= -1e-6 for b in bounds):
                hits.append((t, ci, plane, bounds, p))
        depsgraph = context.evaluated_depsgraph_get()
        found = []
        for _t, ci, plane, bounds, p in sorted(hits, key=lambda h: h[0]):
            found = engine.objects_at(context, s, p, plane, depsgraph, ci, bounds)
            if found:
                break
        if not found:
            return {'PASS_THROUGH'}  # Blender's own click-select, as usual
        active = context.view_layer.objects.active
        # clicking again where parts overlap cycles through them
        ob = found[(found.index(active) + 1) % len(found)] if active in found and len(found) > 1 else found[0]
        if self.extend:
            if ob.select_get() and ob == active:
                ob.select_set(False)
                return {'FINISHED'}
        else:
            for o2 in context.selected_objects:
                o2.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        return {'FINISHED'}


class CROSSCUT_OT_section(bpy.types.Operator):
    """Section the view along an axis (Section mode keeps one side; Slice keeps a slice)"""
    bl_idname = "crosscut.section"
    bl_label = "Section"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", ""), ('OBJECT', "Object", "")],
                       default='Z')
    mode: EnumProperty(items=[('KEEP', "Keep", "Keep the current mode (Section if off)"),
                              ('LAST', "Last", "The panel's axis buttons: from off, turn the last used mode "
                                               "on, keeping the plane's position if the axis is unchanged; "
                                               "from on, re-aim, or turn off if it's this axis already"),
                              ('SECTION', "Section", ""), ('SLICE', "Slice", "")], default='KEEP')

    @classmethod
    def description(cls, _context, props):
        return f"Section the view with a plane normal to {props.axis}"

    def execute(self, context):
        s = _s(context)
        was_off = s.mode == 'OFF'
        changed_axis = s.orientation != self.axis
        if self.mode == 'LAST' and not was_off:
            # the panel's axis buttons while on: a lit one turns off, another one re-aims
            if changed_axis:
                s.orientation = self.axis
            else:
                s.last_mode = s.mode
                s.mode = 'OFF'
            tag_redraw()
            return {'FINISHED'}
        if self.mode == 'LAST' and was_off:
            # the panel's axis buttons while off: choose the plane and start, as View does
            if changed_axis or (self.axis == 'OBJECT' and not engine.is_shown(context, s.plane_object)):
                s.orientation = self.axis
                s.placed = True
            _switch_on(context, s, s.last_mode if s.last_mode in {'SECTION', 'SLICE'} else 'SECTION')
            tag_redraw()
            return {'FINISHED'}
        s.orientation = self.axis  # re-centres when the axis changes
        mode = self.mode if self.mode != 'KEEP' else (s.mode if not was_off else 'SECTION')
        if was_off:
            s.placed = True  # centred just now or by the axis change below
            s.offset = _center_offset(context, s)
            _switch_on(context, s, mode)
        else:
            s.mode = mode
            if changed_axis:
                _face_viewer(context, s)
        s.last_mode = s.mode
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_toggle(bpy.types.Operator):
    """Turn Crosscut on (last used mode) or off"""
    bl_idname = "crosscut.toggle"
    bl_label = "Toggle Crosscut"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _s(context)
        if s.mode == 'OFF':
            _switch_on(context, s, s.last_mode if s.last_mode in {'SECTION', 'SLICE'} else 'SECTION')
        else:
            s.last_mode = s.mode
            s.mode = 'OFF'
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_toggle_slice(bpy.types.Operator):
    """Switch between Section (keep one side) and Slice (show only the cross-section)"""
    bl_idname = "crosscut.toggle_slice"
    bl_label = "Section / Slice"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _s(context)
        s.mode = 'SECTION' if s.mode == 'SLICE' else 'SLICE'
        s.last_mode = s.mode
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_toggle_caps(bpy.types.Operator):
    """Switch between seeing backfaces (native clipping look) and filled cut faces"""
    bl_idname = "crosscut.toggle_caps"
    bl_label = "Toggle Fill"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _s(context)
        if s.cap_style == 'BACKFACES':
            s.cap_style = s.last_cap_style if s.last_cap_style in {'SOLID', 'HATCH', 'PRINT'} else 'HATCH'
        else:
            s.last_cap_style = s.cap_style
            s.cap_style = 'BACKFACES'
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_flip(bpy.types.Operator):
    """Keep the other side of the section plane"""
    bl_idname = "crosscut.flip"
    bl_label = "Flip Side"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _s(context)
        s.flip = not s.flip
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_step(bpy.types.Operator):
    """Move the plane by the step distance"""
    bl_idname = "crosscut.step"
    bl_label = "Step Plane"
    bl_options = {'REGISTER'}  # no undo push per wheel tick

    direction: IntProperty(default=1)
    multiplier: FloatProperty(default=1.0, min=0.0)
    clip_axis: IntProperty(default=-1, description="Which of a clipping region's axes to slide; -1 is the one facing you")

    @classmethod
    def poll(cls, context):
        if context.scene is None:
            return False
        rv3d = engine.view_rv3d(context)
        return context.scene.crosscut.mode != 'OFF' or (rv3d is not None and rv3d.use_clip_planes)

    def execute(self, context):
        s = _s(context)
        size = s.layer_thickness if s.print_preview and s.mode != 'OFF' else s.step  # Print Preview steps a layer
        delta = size * self.multiplier * (1 if self.direction >= 0 else -1)
        if s.mode == 'OFF':  # a clipping region
            from . import draw
            rv3d = engine.view_rv3d(context)
            axes = engine.clip_axes(rv3d)
            if self.clip_axis >= 0 and self.clip_axis < len(axes):
                axis = axes[self.clip_axis][0]
            else:
                axis = engine.clip_facing_axis(rv3d)
            if axis is None:
                return {'CANCELLED'}
            engine.shift_clip(rv3d, axis, delta)
            draw.request_tint_removal(rv3d)
        else:
            s.offset += delta
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_center(bpy.types.Operator):
    """Move the plane to the middle of the scrub range (0.5)"""
    bl_idname = "crosscut.center"
    bl_label = "Center"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _s(context)
        s.offset = _center_offset(context, s)
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_to_cursor(bpy.types.Operator):
    """Move the plane through the 3D cursor"""
    bl_idname = "crosscut.to_cursor"
    bl_label = "To Cursor"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _s(context)
        f = engine.plane_frame(s)
        if f is None:
            return {'CANCELLED'}
        n, base = f
        s.offset = float(n @ np.array(context.scene.cursor.location)) - base
        tag_redraw()
        return {'FINISHED'}


def _selection_point(context):
    ob = context.active_object
    if context.mode == 'EDIT_MESH' and ob is not None and ob.type == 'MESH':
        ob.update_from_editmode()
        me = ob.data
        sel = np.zeros(len(me.vertices), dtype=bool)
        me.vertices.foreach_get("select", sel)
        if sel.any():
            co = np.empty(len(me.vertices) * 3)
            me.vertices.foreach_get("co", co)
            p = co.reshape(-1, 3)[sel].mean(0)
            m = np.array(ob.matrix_world)
            return m[:3, :3] @ p + m[:3, 3]
    obs = context.selected_objects or ([ob] if ob else [])
    if not obs:
        return None
    pts = np.concatenate([engine._corners(o) for o in obs])
    return 0.5 * (pts.min(0) + pts.max(0))


class CROSSCUT_OT_to_selection(bpy.types.Operator):
    """Move the plane through the selection (selected vertices in Edit Mode, else the
    centre of the selected objects' bounds)"""
    bl_idname = "crosscut.to_selection"
    bl_label = "To Selection"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = _s(context)
        f = engine.plane_frame(s)
        p = _selection_point(context)
        if f is None or p is None:
            self.report({'WARNING'}, "Nothing selected")
            return {'CANCELLED'}
        n, base = f
        s.offset = float(n @ p) - base
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_add_plane(bpy.types.Operator):
    """Add an Empty to use as a freely placed section plane (its local Z is the normal)"""
    bl_idname = "crosscut.add_plane"
    bl_label = "Add Plane Object"
    bl_options = {'REGISTER', 'UNDO'}

    align: EnumProperty(
        items=[('VIEW', "View", "Face the current view"),
               ('CURRENT', "Current", "Match the current section plane")],
        default='VIEW',
    )

    def execute(self, context):
        s = _s(context)
        rv3d = context.region_data or engine.view_rv3d(context)
        loc = context.scene.cursor.location.copy()
        if self.align == 'VIEW' and rv3d is not None:
            # view-local +Z points at the viewer; Section keeps the side opposite
            # the normal, so the half nearest the viewer is the one cut away
            rot = rv3d.view_rotation.to_matrix()
        else:
            f = engine.plane_frame(s)
            n = Vector(f[0]) if f else Vector((0, 0, 1))
            if f:
                loc = loc - n * (n.dot(loc) - (f[1] + s.offset))
            rot = n.to_track_quat('Z', 'Y').to_matrix()
        ob = s.plane_object
        if ob is None or ob.type != 'EMPTY':  # never move a part that serves as the plane
            ob = bpy.data.objects.new("Crosscut Plane", None)
            ob.empty_display_type = 'SINGLE_ARROW'
            pts = engine.target_points(context, s)
            size = float(np.linalg.norm(pts.max(0) - pts.min(0))) * 0.3 if len(pts) else 1.0
            ob.empty_display_size = max(size, 1e-3)
            context.scene.collection.objects.link(ob)
        ob.matrix_world = Matrix.Translation(loc) @ rot.to_4x4()
        s.plane_object = ob
        s.object_axis = 'Z'
        s.orientation = 'OBJECT'
        s.offset = 0.0
        if s.mode == 'OFF':
            s.mode = 'SECTION'
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_layer_from_printer(bpy.types.Operator):
    bl_idname = "crosscut.layer_from_printer"
    bl_label = "Layer Thickness from Printer"

    @classmethod
    def description(cls, context, _props):
        t, name = engine.printer_layer(context.scene)
        return f"Use the layer thickness of {name}: {t:g} mm (Bucket Builder's printer, or the MJF 5600 without it)"

    def execute(self, context):
        s = _s(context)
        s.layer_thickness, name = engine.printer_layer(context.scene)
        self.report({'INFO'}, f"Layer thickness from {name}")
        tag_redraw()
        return {'FINISHED'}


class CROSSCUT_OT_use_bounds(bpy.types.Operator):
    """Use the active object's bounds as the scrub range (e.g. a build volume)"""
    bl_idname = "crosscut.use_bounds"
    bl_label = "Use Active as Range"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.active_object is not None

    def execute(self, context):
        s = _s(context)
        s.range_source = 'OBJECT'
        s.range_object = context.active_object
        tag_redraw()
        return {'FINISHED'}


classes = (
    CROSSCUT_OT_set_mode,
    CROSSCUT_OT_clip,
    CROSSCUT_OT_measure,
    CROSSCUT_OT_measure_clear,
    CROSSCUT_OT_from_view,
    CROSSCUT_OT_select_section,
    CROSSCUT_OT_section,
    CROSSCUT_OT_toggle,
    CROSSCUT_OT_toggle_slice,
    CROSSCUT_OT_toggle_caps,
    CROSSCUT_OT_flip,
    CROSSCUT_OT_step,
    CROSSCUT_OT_center,
    CROSSCUT_OT_to_cursor,
    CROSSCUT_OT_to_selection,
    CROSSCUT_OT_add_plane,
    CROSSCUT_OT_layer_from_printer,
    CROSSCUT_OT_use_bounds,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
