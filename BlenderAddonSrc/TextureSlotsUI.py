"""Manage texture slots: the High model's textures and which one each
Low-poly material shows.

A `_L_` model draws with its High model's textures, by index. The dialog
lists the High model's slots and lets each Low material pick one; the
material's image switches to that slot's PNG right away (viewport preview),
OK keeps it and Cancel puts back the images the dialog opened with. The Low
model's export writes the new image as a texture reassignment
(``DesiredTextureAssignments``).
"""

import os
import textwrap

import bpy
import bpy.utils.previews
from bpy.props import BoolProperty, CollectionProperty, IntProperty, StringProperty

from . import ModelCheckCore
from . import SluggiePath
from . import TextureSlotsCore
from .ExportTextures import _connected_image_texture_nodes
from .SceneModels import (
    _find_target_armature as _target_armature,
    _no_target_armature_message,
    _sluggies_armatures,
)


def _lod_pair(context, arm_obj):
    """``(high armature or None, low armature or None)`` for *arm_obj* and
    its partner among the scene's Sluggies armatures."""
    path = SluggiePath.resolve(arm_obj)
    if not path:
        return None, None
    others = [o for o in _sluggies_armatures(context) if o is not arm_obj]
    if TextureSlotsCore.is_low_path(path):
        high = _pick_partner_armature([o for o in others
                                       if TextureSlotsCore.is_lod_pair(SluggiePath.resolve(o), path)], path)
        return high, arm_obj
    low = _pick_partner_armature([o for o in others
                                  if TextureSlotsCore.is_lod_pair(path, SluggiePath.resolve(o))], path)
    return arm_obj, low


_FEATURE = "Manage texture slots"


def _missing_high_hint(context, arm_obj):
    """Why :func:`_lod_pair` found no High model for *arm_obj*: its own
    .sluggie is missing, its High partner is loaded but that model's .sluggie
    is missing, or no High partner is loaded at all."""
    path = SluggiePath.resolve(arm_obj)
    if not path:
        return SluggiePath.missing_message(arm_obj, _FEATURE)
    # The partner is paired by the path it records, which still names its
    # folder when the file itself is gone.
    for other in _sluggies_armatures(context):
        if other is not arm_obj and TextureSlotsCore.is_lod_pair(SluggiePath.stored(other), path):
            return SluggiePath.missing_message(other, _FEATURE)
    return ("No high-poly model of this character is loaded. Import its "
            ".sluggie too: the low-poly model uses the high-poly model's "
            "textures, so its slots are listed from there.")


def _pick_partner_armature(matches, path):
    """The armature among *matches* (all from the partner folder) whose file
    pairs with *path*: several variants of one model may be loaded. The
    first match when the rule leaves several."""
    if len(matches) <= 1:
        return matches[0] if matches else None
    by_path = {}
    for obj in matches:
        by_path.setdefault(SluggiePath.resolve(obj), obj)
    return by_path.get(ModelCheckCore.pick_partner(list(by_path), path), matches[0])


def _low_materials(low_arm):
    """``(material, image node)`` for every material of the Low model's
    meshes that shows exactly one image, in slot order, each once."""
    seen = set()
    found = []
    for obj in sorted(low_arm.children_recursive, key=lambda o: o.name):
        if obj.type != 'MESH':
            continue
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or mat.name in seen:
                continue
            seen.add(mat.name)
            nodes = _connected_image_texture_nodes(mat)
            if len(nodes) == 1:
                found.append((mat, nodes[0]))
    return found


def _image_file_name(node):
    image = getattr(node, 'image', None)
    if image is None:
        return ''
    path = image.filepath_raw or image.filepath or ''
    return os.path.basename(os.path.normpath(bpy.path.abspath(path))) if path else ''


# The open dialog's High tex/ folder and slot file names by index: a Low
# item's update callback sees only the item, not the operator.
# 'loaded' names the images the preview created, so that the ones left
# without users can be removed when the dialog closes.
_preview = {'tex_dir': '', 'slots': {}, 'loaded': set(), 'icons': {}}

# Thumbnails of the slots' PNGs (bpy.utils.previews), made in invoke() and
# cleared when the dialog closes, so an edited PNG shows anew next time.
_thumbnails = None
_THUMB_SCALE = 2.5   # thumbnail edge in UI units


def _thumbnail_icon(path):
    """The icon id of *path*'s thumbnail, loaded now so the dialog's first
    draw shows it; 0 when it cannot be loaded."""
    if _thumbnails is None or not os.path.isfile(path):
        return 0
    thumb = _thumbnails.get(path) or _thumbnails.load(path, path, 'IMAGE')
    try:
        thumb.icon_size[:]   # reading the size makes Blender load it right away
        thumb.image_size[:]
    except (AttributeError, RuntimeError):
        pass
    return thumb.icon_id


def _builtin_icon(name):
    return bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items[name].value


def _draw_thumbnail(layout, slot_index):
    """A square thumbnail of the slot's PNG; a same-sized placeholder when
    the slot has none (missing PNG, no such slot)."""
    icon = _preview['icons'].get(slot_index) or _builtin_icon('IMAGE_DATA')
    layout.template_icon(icon_value=icon, scale=_THUMB_SCALE)


def _load_preview_image(path):
    count = len(bpy.data.images)
    image = bpy.data.images.load(path, check_existing=True)
    if len(bpy.data.images) > count:
        _preview['loaded'].add(image.name)
    return image


def _close_preview():
    """Remove the images the preview loaded and nothing uses any more (a
    drag through ten slots loads ten), and forget the dialog's folder."""
    for name in _preview['loaded']:
        image = bpy.data.images.get(name)
        if image is not None and image.users == 0:
            bpy.data.images.remove(image)
    _preview.update(tex_dir='', slots={}, loaded=set(), icons={})
    if _thumbnails is not None:
        _thumbnails.clear()


def _material_image_node(material_name):
    mat = bpy.data.materials.get(material_name)
    nodes = _connected_image_texture_nodes(mat) if mat is not None else []
    return nodes[0] if len(nodes) == 1 else None


def _original_image(item):
    return bpy.data.images.get(item.original_image) if item.original_image else None


def _set_node_image(node, image):
    if node.image != image:
        node.image = image


def _preview_texture_index(item, context):
    """Show the picked slot's PNG on the material right away; the image the
    dialog opened with for its original slot, or a slot that is missing."""
    node = _material_image_node(item.material_name)
    if node is None:
        return
    image = None
    if item.texture_index != item.original_index:
        file_name = _preview['slots'].get(item.texture_index)
        path = os.path.join(_preview['tex_dir'], file_name) if file_name else ''
        if path and os.path.isfile(path):
            image = _load_preview_image(path)
    _set_node_image(node, image or _original_image(item))


class SluggiesTextureSlot(bpy.types.PropertyGroup):
    index: IntProperty()  # type: ignore[valid-type]
    file_name: StringProperty()  # type: ignore[valid-type]
    added: BoolProperty()  # type: ignore[valid-type]
    missing: BoolProperty()  # type: ignore[valid-type]


class SluggiesLowTextureItem(bpy.types.PropertyGroup):
    material_name: StringProperty()  # type: ignore[valid-type]
    original_index: IntProperty(default=-1)  # type: ignore[valid-type]
    original_image: StringProperty()  # type: ignore[valid-type]
    texture_index: IntProperty(  # type: ignore[valid-type]
        name="Texture index", min=0,
        description="High-model texture slot this low-poly material shows",
        update=_preview_texture_index,
    )


class SLUGGIES_OT_manage_texture_slots(bpy.types.Operator):
    """List the High model's texture slots and pick the one each Low-poly material shows"""
    bl_idname = "sluggies.manage_texture_slots"
    bl_label = "Manage texture slots"
    bl_description = ("List the high-poly model's texture slots and choose which slot each "
                      "low-poly material uses")
    bl_options = {"UNDO"}

    slots: CollectionProperty(type=SluggiesTextureSlot)  # type: ignore[valid-type]
    items: CollectionProperty(type=SluggiesLowTextureItem)  # type: ignore[valid-type]
    high_name: StringProperty()  # type: ignore[valid-type]
    low_name: StringProperty()  # type: ignore[valid-type]
    tex_dir: StringProperty()  # type: ignore[valid-type]
    hint: StringProperty()  # type: ignore[valid-type]

    @classmethod
    def poll(cls, context):
        if _target_armature(context) is None:
            cls.poll_message_set(_no_target_armature_message(context))
            return False
        return True

    def invoke(self, context, event):
        self.slots.clear()
        self.items.clear()
        self.hint = ''
        high_arm, low_arm = _lod_pair(context, _target_armature(context))
        self.high_name = high_arm.name if high_arm else ''
        self.low_name = low_arm.name if low_arm else ''
        if high_arm is None:
            self.hint = _missing_high_hint(context, _target_armature(context))
        else:   # without a Low model only the High model's slots are listed
            high_path = SluggiePath.resolve(high_arm)
            try:
                model = SluggiePath.load_model(high_path)
            except (OSError, ValueError) as exc:
                self.hint = f"Could not read {high_path}: {exc}"
                model = {}
            self.tex_dir = os.path.join(os.path.dirname(os.path.abspath(high_path)), 'tex')
            slots = TextureSlotsCore.texture_slots(model)
            _preview['tex_dir'] = self.tex_dir
            _preview['slots'] = {index: file_name for index, file_name, _added in slots}
            _preview['loaded'] = set()
            _preview['icons'] = {}
            if _thumbnails is not None:
                _thumbnails.clear()
            for slot in slots:
                entry = self.slots.add()
                entry.index, entry.file_name, entry.added = slot
                # checked once here, not in draw(), which runs on every hover
                path = os.path.join(self.tex_dir, entry.file_name)
                entry.missing = not os.path.isfile(path)
                if not entry.missing:
                    _preview['icons'][entry.index] = _thumbnail_icon(path)
            if not slots and not self.hint:
                self.hint = f"{high_arm.name} has no texture slots."
            for mat, node in _low_materials(low_arm) if slots and low_arm is not None else []:
                file_name = _image_file_name(node)
                current = TextureSlotsCore.slot_for_file(slots, file_name)
                if current is None and not file_name:
                    # no PNG found on import: the material still binds its own index
                    current = int(mat.get('TextureIndex', -1))
                if current is None or not 0 <= current < len(slots):
                    continue  # an image that is no High texture: not ours to rebind
                item = self.items.add()
                item.material_name = mat.name
                # cached before texture_index: its update callback reads them
                item.original_index = current
                item.original_image = node.image.name if node.image else ''
                item.texture_index = current
        return context.window_manager.invoke_props_dialog(self, width=740)

    def _slot_name(self, index):
        names = getattr(self, '_slot_names', None)
        if names is None or len(names) != len(self.slots):
            # draw() asks once per listed material per redraw: index the slots once
            names = self._slot_names = {slot.index: slot.file_name for slot in self.slots}
        return names.get(index)

    def draw(self, context):
        layout = self.layout
        if self.hint:
            col = layout.column(align=True)
            for number, line in enumerate(textwrap.wrap(self.hint, 90)):
                col.label(text=line, icon='INFO' if number == 0 else 'BLANK1')
            return

        layout.label(text=f"High-poly texture slots ({self.high_name})")
        grid = layout.box().grid_flow(row_major=True, columns=2, even_columns=True)
        for slot in self.slots:
            row = grid.row()
            _draw_thumbnail(row, slot.index)
            col = row.column(align=True)
            col.label(text=f"Slot {slot.index}" + ("  (added)" if slot.added else ""))
            col.label(text=slot.file_name)
            if slot.missing:
                col.label(text="PNG missing in tex/", icon='ERROR')

        layout.separator()
        if not self.low_name:
            layout.label(text="Low-poly materials")
            layout.box().label(text="No low-poly (L_) model of this character is loaded. Import it "
                                    "to choose the textures its materials use.", icon='INFO')
            return
        layout.label(text=f"Low-poly materials ({self.low_name})")
        box = layout.box()
        if not self.items:
            box.label(text="No low-poly material shows one of these textures", icon='INFO')
        grid = box.grid_flow(row_major=True, columns=2, even_columns=True)
        for item in self.items:
            row = grid.row()
            _draw_thumbnail(row, item.texture_index)
            col = row.column(align=True)
            col.label(text=item.material_name, icon='MATERIAL')
            # the slot index field takes a quarter of the line, the texture name the rest
            line = col.split(factor=0.25, align=True)
            line.prop(item, 'texture_index', text="")
            name = self._slot_name(item.texture_index)
            line.label(text=name or "no such slot", icon='NONE' if name else 'ERROR')
        layout.label(text="Export the low-poly model to apply; patch the high-poly model first.",
                     icon='INFO')

    def execute(self, context):
        if self.hint:
            _close_preview()
            return {"CANCELLED"}
        # The preview already set the images; this reports the result (and
        # sets them again, should an update have been missed).
        changed, errors = 0, []
        for item in self.items:
            if item.texture_index == item.original_index:
                continue
            file_name = self._slot_name(item.texture_index)
            node = _material_image_node(item.material_name)
            if file_name is None or node is None:
                errors.append(f"{item.material_name}: slot {item.texture_index} does not exist")
                continue
            path = os.path.join(self.tex_dir, file_name)
            if not os.path.isfile(path):
                errors.append(f"{item.material_name}: {path} not found")
                continue
            _set_node_image(node, _load_preview_image(path))
            changed += 1
        _close_preview()
        for message in errors:
            self.report({"ERROR"}, message)
        if changed:
            self.report({"INFO"}, f"{changed} low-poly material(s) now use another texture slot; "
                                  "export the low-poly model to apply")
        return {"FINISHED"} if changed or not errors else {"CANCELLED"}

    def cancel(self, context):
        """Put back the images the dialog opened with."""
        for item in self.items:
            node = _material_image_node(item.material_name)
            if node is not None:
                _set_node_image(node, _original_image(item))
        _close_preview()


_CLASSES = (SluggiesTextureSlot, SluggiesLowTextureItem, SLUGGIES_OT_manage_texture_slots)


def register():
    global _thumbnails
    _thumbnails = bpy.utils.previews.new()
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    global _thumbnails
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    if _thumbnails is not None:
        bpy.utils.previews.remove(_thumbnails)
        _thumbnails = None
