"""Check Models dialog: one box per object with its findings, a Fix
checkbox where a fix exists (none ticked by default), else a button for the
tool that fixes it by hand, and a Go to button. OK runs the ticked fixes as
one undo step, then reports what is left."""

import json

import bmesh
import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, StringProperty

from . import ModelCheck
from . import ModelCheckCore as core
from . import SubmeshOps
from .EnumItems import _cached_enum_items, _drop_enum_items, _set_enum_items

SEVERITY_ICON = {core.ERROR: 'CANCEL', core.WARNING: 'ERROR', core.INFO: 'INFO'}
DIALOG_MIN_WIDTH = 600
# Label column / Fix-or-Go-to column.
SPLIT_FACTOR = 0.64


class SluggiesCheckRow(bpy.types.PropertyGroup):
    object_name: StringProperty()  # type: ignore[valid-type]
    severity: StringProperty()  # type: ignore[valid-type]
    text: StringProperty()  # type: ignore[valid-type]
    detail: StringProperty()  # type: ignore[valid-type]
    fix_id: StringProperty()  # type: ignore[valid-type]
    fix_args: StringProperty()  # type: ignore[valid-type]
    action_id: StringProperty()  # type: ignore[valid-type]
    action_args: StringProperty()  # type: ignore[valid-type]
    fix: BoolProperty(name="Fix", description="Fix this automatically on OK", default=False)  # type: ignore[valid-type]


class SluggiesCheckSize(bpy.types.PropertyGroup):
    model_name: StringProperty()  # type: ignore[valid-type]
    text: StringProperty()  # type: ignore[valid-type]


class SLUGGIES_OT_check_detail(bpy.types.Operator):
    """A finding's label; the tooltip holds the long explanation and a click
    copies it to the Info editor."""
    bl_idname = "sluggies.check_detail"
    bl_label = "Finding"
    bl_options = {'INTERNAL'}

    detail: StringProperty()  # type: ignore[valid-type]

    @classmethod
    def description(cls, context, properties):
        return properties.detail

    def execute(self, context):
        self.report({'INFO'}, self.detail)
        return {'FINISHED'}


def _unhide_collections(layer_collection, obj):
    """Un-exclude and unhide every layer collection on the path to *obj*."""
    if obj.name in layer_collection.collection.objects:
        return True
    for child in layer_collection.children:
        if _unhide_collections(child, obj):
            child.exclude = False
            child.hide_viewport = False
            child.collection.hide_viewport = False
            return True
    return False


def _frame_selected(context):
    for area in context.screen.areas:
        if area.type == 'VIEW_3D':
            region = next(r for r in area.regions if r.type == 'WINDOW')
            with context.temp_override(area=area, region=region):
                bpy.ops.view3d.view_selected()
            break


def _go_to(context, obj):
    """Object Mode, *obj* unhidden, the only selected object and active."""
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    _unhide_collections(context.view_layer.layer_collection, obj)
    obj.hide_viewport = False
    obj.hide_set(False)
    for other in context.view_layer.objects:
        other.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


class SLUGGIES_OT_check_goto(bpy.types.Operator):
    bl_idname = "sluggies.check_goto"
    bl_label = "Go to"
    bl_description = "Unhide, select and frame this object"
    bl_options = {'INTERNAL'}

    object_name: StringProperty()  # type: ignore[valid-type]

    def execute(self, context):
        obj = bpy.data.objects.get(self.object_name)
        if obj is None:
            self.report({'WARNING'}, f"{self.object_name} no longer exists")
            return {'CANCELLED'}
        try:
            _go_to(context, obj)
            _frame_selected(context)
        except RuntimeError as exc:   # Blender refused a mode, visibility or selection change
            self.report({'WARNING'}, f"{self.object_name}: {exc}")
            return {'CANCELLED'}
        return {'FINISHED'}


def _go_to_bones(context, arm, bones):
    """Edit Mode on *arm* with *bones* unhidden, selected and framed."""
    for name in bones:
        bone = arm.data.bones.get(name)
        if bone is not None:
            for collection in bone.collections:
                collection.is_visible = True
    bpy.ops.object.mode_set(mode='EDIT')
    edit_bones = arm.data.edit_bones
    for ebone in edit_bones:
        ebone.select = ebone.select_head = ebone.select_tail = False
    found = [edit_bones[name] for name in bones if name in edit_bones]
    if not found:
        raise ValueError(f"bones {', '.join(bones)} are gone")
    for ebone in found:
        ebone.hide = False
        ebone.select = ebone.select_head = ebone.select_tail = True
    edit_bones.active = found[0]
    _frame_selected(context)


def _select_unweighted(context, obj, vertices):
    """Edit Mode on every mesh the open check lists unweighted vertices for
    (*obj* active), every vertex deselected, then those vertices selected."""
    targets = {obj.name: vertices}
    for row in context.window_manager.sluggies_check_rows:
        if row.action_id == "select_unweighted" and row.object_name not in targets:
            targets[row.object_name] = json.loads(row.action_args).get("vertices", [])
    meshes = []
    for name, indices in targets.items():
        mesh_obj = bpy.data.objects.get(name)
        if mesh_obj is None or mesh_obj.type != 'MESH':
            continue
        if mesh_obj is not obj:
            _unhide_collections(context.view_layer.layer_collection, mesh_obj)
            mesh_obj.hide_viewport = False
            mesh_obj.hide_set(False)
            mesh_obj.select_set(True)
        meshes.append((mesh_obj, indices))
    bpy.ops.object.mode_set(mode='EDIT')
    context.tool_settings.mesh_select_mode = (True, False, False)
    total = 0
    for mesh_obj, indices in meshes:
        bm = bmesh.from_edit_mesh(mesh_obj.data)
        bm.verts.ensure_lookup_table()
        for elements in (bm.faces, bm.edges, bm.verts):
            for element in elements:
                element.select_set(False)
        for index in indices:
            if index < len(bm.verts):   # the mesh may have changed since the check
                bm.verts[index].hide_set(False)
                bm.verts[index].select_set(True)
                total += 1
        bm.select_flush_mode()
        bmesh.update_edit_mesh(mesh_obj.data, loop_triangles=False, destructive=False)
    if not total:
        raise ValueError("No unweighted vertices left to select; run Check Models again")
    _frame_selected(context)


_REBIND_ENUM = 'check.rebind_armature'


def _rebind_items(context):
    """The Sluggies armatures a mesh can be rebound to: those of the view layer."""
    names = sorted(o.name for o in context.view_layer.objects if ModelCheck.is_sluggies_armature(o))
    return [(name, name, f"Follow {name}", index) for index, name in enumerate(names)] \
        or [('NONE', "No Sluggies armature", "This scene has no imported Sluggies armature", 0)]


def _rebind_armature_items(self, context):
    return _cached_enum_items(_REBIND_ENUM, context.scene.as_pointer(), lambda: _rebind_items(context))


class SLUGGIES_OT_rebind_armature(bpy.types.Operator):
    """Point the active mesh's Armature modifier at a Sluggies armature of the scene, and parent the mesh to it when it has no parent in the scene"""
    bl_idname = "sluggies.rebind_armature"
    bl_label = "Rebind to Armature"
    bl_options = {'REGISTER', 'UNDO'}

    armature: EnumProperty(  # type: ignore[valid-type]
        name="Armature",
        description="The Sluggies armature the mesh follows from now on",
        items=_rebind_armature_items,
    )

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT':
            cls.poll_message_set("Switch to Object Mode")
            return False
        obj = context.active_object
        if obj is None or obj.type != 'MESH':
            cls.poll_message_set("Select a mesh")
            return False
        return True

    def invoke(self, context, event):
        items = _rebind_items(context)
        _set_enum_items(_REBIND_ENUM, context.scene.as_pointer(), items)
        if items[0][0] == 'NONE':
            self.report({'WARNING'}, items[0][2])
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        layout.label(text=f"Mesh: {obj.name}", icon='MESH_DATA')
        layout.prop(self, "armature")
        if obj.parent is None or ModelCheck.parent_is_gone(context, obj):
            layout.label(text="The mesh is parented to it too; its world position is kept.", icon='INFO')

    def cancel(self, context):
        _drop_enum_items(_REBIND_ENUM)

    def execute(self, context):
        _drop_enum_items(_REBIND_ENUM)
        obj = context.active_object
        arm = context.view_layer.objects.get(self.armature)
        if arm is None or not ModelCheck.is_sluggies_armature(arm):
            self.report({'WARNING'}, f"{self.armature} is not a Sluggies armature of this scene")
            return {'CANCELLED'}
        reparent = obj.parent is None or ModelCheck.parent_is_gone(context, obj)
        SubmeshOps._ensure_armature_modifier(obj, arm)
        if reparent:
            SubmeshOps._parent_keeping_world(obj, arm)
        self.report({'INFO'}, f"{obj.name} now follows {arm.name}"
                    + (" and is parented to it" if reparent else "") + ". Run Check Models again.")
        return {'FINISHED'}


def _run_operator(idname):
    module, name = idname.split('.')
    try:
        getattr(getattr(bpy.ops, module), name)('INVOKE_DEFAULT')
    except RuntimeError as exc:   # the tool's poll refused; its message says why
        raise ValueError(str(exc).replace("Operator bpy.ops." + idname + ".poll() ", "")) from exc


# action_id -> (button label, icon, run(context, obj, **action_args)). Each
# selects its finding's object first, then opens the tool on it.
ACTIONS = {
    "locate_sluggie": ("Locate source .sluggie", 'FILE_REFRESH',
                       lambda context, obj: _run_operator("sluggies.locate_sluggie")),
    "goto_bones": ("Go to bones", 'BONE_DATA',
                   lambda context, obj, bones: _go_to_bones(context, obj, bones)),
    "select_unweighted": ("Select unweighted verts", 'VERTEXSEL',
                          lambda context, obj, vertices: _select_unweighted(context, obj, vertices)),
    "reassign_bone": ("Reassign bone", 'BONE_DATA',
                      lambda context, obj: _run_operator("sluggies.reassign_bone")),
    "texture_slots": ("Manage texture slots", 'TEXTURE',
                      lambda context, obj: _run_operator("sluggies.manage_texture_slots")),
    "make_submesh": ("Make into submesh", 'MESH_DATA',
                     lambda context, obj: _run_operator("sluggies.make_submesh")),
    "rebind_armature": ("Rebind to armature", 'ARMATURE_DATA',
                        lambda context, obj: _run_operator("sluggies.rebind_armature")),
    "find_missing": ("Find missing files", 'FILEBROWSER',
                     lambda context, obj: _run_operator("file.find_missing_files")),
}


class SLUGGIES_OT_check_action(bpy.types.Operator):
    bl_idname = "sluggies.check_action"
    bl_label = "Open tool"
    bl_description = "Select the object and open the tool that fixes this"
    bl_options = {'INTERNAL'}

    action_id: StringProperty()  # type: ignore[valid-type]
    action_args: StringProperty()  # type: ignore[valid-type]

    @classmethod
    def description(cls, context, properties):
        return {
            "locate_sluggie": "Select the armature and pick its .sluggie file",
            "goto_bones": "Select these bones in the armature's Edit Mode and frame them",
            "select_unweighted": "Enter Edit Mode on every mesh with unweighted vertices, deselect "
                                 "everything and select only the vertices with no weight on a bone",
            "reassign_bone": "Select the mesh and open Reassign to New Bone",
            "texture_slots": "Select the mesh and open Manage texture slots",
            "make_submesh": "Select the mesh and open Make Active Mesh into a Submesh",
            "rebind_armature": "Select the mesh and pick the Sluggies armature it follows from now on",
            "find_missing": "Run Blender's Find Missing Files: pick a folder to search, and every missing "
                            "image found there by name is relinked. Run Check Models again after",
        }.get(properties.action_id, cls.bl_description)

    def execute(self, context):
        args = json.loads(self.action_args or "{}")
        name = args.pop("object", "")
        obj = bpy.data.objects.get(name)
        if obj is None:
            self.report({'WARNING'}, f"{name} no longer exists")
            return {'CANCELLED'}
        try:
            _go_to(context, obj)
            ACTIONS[self.action_id][2](context, obj, **args)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        except RuntimeError as exc:   # Blender refused a mode, visibility or selection change
            self.report({'WARNING'}, f"{name}: {exc}")
            return {'CANCELLED'}
        return {'FINISHED'}


# action_id -> (label, icon, tooltip) for findings no tool fixes: the Fix
# column says what to do instead.
HINTS = {
    "export_high": ("Export high model to update", 'EXPORT',
                    "Low shows High's textures by index, as last exported. Export High first to add one"),
}


class SLUGGIES_OT_check_hint(bpy.types.Operator):
    """What to do about a finding no tool fixes; the tooltip explains, a
    click copies it to the Info editor."""
    bl_idname = "sluggies.check_hint"
    bl_label = "Hint"
    bl_options = {'INTERNAL'}

    hint_id: StringProperty()  # type: ignore[valid-type]

    @classmethod
    def description(cls, context, properties):
        return HINTS.get(properties.hint_id, ("", "", ""))[2]

    def execute(self, context):
        self.report({'INFO'}, HINTS.get(self.hint_id, ("", "", ""))[2])
        return {'FINISHED'}


def _fill_rows(context):
    wm = context.window_manager
    rows, sizes = wm.sluggies_check_rows, wm.sluggies_check_sizes
    rows.clear()
    sizes.clear()
    scopes = ModelCheck.gather_scopes(context)
    findings = ModelCheck.run_checks(context, scopes)
    for finding in findings:
        row = rows.add()
        row.object_name = finding.object_name
        row.severity = finding.severity
        row.text = finding.text
        row.detail = finding.detail
        row.fix_id = finding.fix_id or ""
        row.fix_args = json.dumps(finding.fix_args)
        row.action_id = finding.action_id or ""
        row.action_args = json.dumps(finding.action_args)
    for scope in scopes:
        try:
            estimate = ModelCheck.estimate_scope_size(scope)
        except Exception as exc:  # an estimate must never stop the check
            print(f"Sluggies: size estimate for {scope.name} failed: {exc}")
            estimate = None
        if estimate is not None:
            size = sizes.add()
            size.model_name = scope.name
            size.text = core.size_line(*estimate)
    return scopes, findings


class SLUGGIES_OT_check_models(bpy.types.Operator):
    """Check every imported Sluggies model for problems export, the patcher or
    the game would refuse, and fix the ones that can be fixed safely"""
    bl_idname = "sluggies.check_models"
    bl_label = "Check Models"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        scopes, findings = _fill_rows(context)
        if not scopes:
            self.report({'WARNING'}, "No imported Sluggies model in this scene")
            return {'CANCELLED'}
        if not findings:
            sizes = [s.text for s in context.window_manager.sluggies_check_sizes]

            def draw_clean(menu, _context):
                menu.layout.label(text="Models are good to go!", icon='CHECKMARK')
                for line in sizes:
                    menu.layout.label(text=line, icon='DISK_DRIVE')
            # A plain popup: no OK/Cancel, and CANCELLED pushes no undo step.
            context.window_manager.popup_menu(draw_clean, title="Check Models")
            return {'CANCELLED'}
        rows = context.window_manager.sluggies_check_rows
        longest = max([len(r.text) for r in rows] + [len(r.object_name) + 8 for r in rows])
        width = max(DIALOG_MIN_WIDTH, int((longest * 7 + 290) * context.preferences.view.ui_scale))
        return context.window_manager.invoke_props_dialog(self, width=width)

    def draw(self, context):
        layout = self.layout
        wm = context.window_manager
        groups = {}
        for row in wm.sluggies_check_rows:
            groups.setdefault(row.object_name, []).append(row)
        for name, group in groups.items():
            box = layout.box()
            split = box.split(factor=SPLIT_FACTOR)
            split.label(text=name, icon='OBJECT_DATA')
            split.operator(SLUGGIES_OT_check_goto.bl_idname, text="Go to",
                           icon='VIEWZOOM').object_name = name
            for row in group:
                split = box.split(factor=SPLIT_FACTOR)
                split.operator(SLUGGIES_OT_check_detail.bl_idname, text=row.text,
                               icon=SEVERITY_ICON.get(row.severity, 'INFO'), emboss=False).detail = row.detail
                if row.fix_id:
                    split.prop(row, "fix", text="Fix automatically")
                elif row.action_id in ACTIONS:
                    label, icon, _run = ACTIONS[row.action_id]
                    op = split.operator(SLUGGIES_OT_check_action.bl_idname, text=label, icon=icon)
                    op.action_id = row.action_id
                    op.action_args = row.action_args
                elif row.action_id in HINTS:
                    label, icon, _tooltip = HINTS[row.action_id]
                    split.operator(SLUGGIES_OT_check_hint.bl_idname, text=label, icon=icon,
                                   emboss=False).hint_id = row.action_id
                elif row.action_id == "show_name":   # what the finding is about, e.g. a texture
                    args = json.loads(row.action_args)
                    split.label(text=args.get("name", ""), icon=args.get("icon", 'IMAGE_DATA'))
                else:
                    split.label(text="")
        sizes = wm.sluggies_check_sizes
        if len(sizes):
            layout.separator()
            for size in sizes:
                layout.label(text=f"{size.model_name}: {size.text}", icon='DISK_DRIVE')

    def execute(self, context):
        wm = context.window_manager
        requests = [(row.fix_id, json.loads(row.fix_args))
                    for row in wm.sluggies_check_rows if row.fix_id and row.fix]
        if not requests:
            return {'CANCELLED'}
        fixed, failed, messages, notes = ModelCheck.run_fixes(context, requests)
        _scopes, left = _fill_rows(context)
        summary = core.fix_summary(fixed, failed, len(left))
        self.report({'INFO'}, summary)
        for message in messages + notes:
            self.report({'WARNING'}, message)

        def draw_summary(menu, _context):
            menu.layout.label(text=summary)
            for message in messages:
                menu.layout.label(text=message, icon='ERROR')
            for note in notes:
                menu.layout.label(text=note, icon='INFO')
        wm.popup_menu(draw_summary, title="Check Models", icon='INFO')
        return {'FINISHED'}


CLASSES = (
    SluggiesCheckRow, SluggiesCheckSize, SLUGGIES_OT_check_detail, SLUGGIES_OT_check_goto,
    SLUGGIES_OT_rebind_armature, SLUGGIES_OT_check_action, SLUGGIES_OT_check_hint, SLUGGIES_OT_check_models,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.sluggies_check_rows = CollectionProperty(type=SluggiesCheckRow)
    bpy.types.WindowManager.sluggies_check_sizes = CollectionProperty(type=SluggiesCheckSize)


def unregister():
    del bpy.types.WindowManager.sluggies_check_sizes
    del bpy.types.WindowManager.sluggies_check_rows
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
