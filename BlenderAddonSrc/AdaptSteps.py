"""Adapt Model: the table of its steps (``_ADAPT_STEPS``: label, description, order), read by every step's
operator for its tooltip and by the panel for the box, and the summary report the steps share.

Imports no tools module. Never imports ``SluggiesToolsPanel``.
"""

import bpy


# The 'Adapt' box: guided steps for porting a model from elsewhere onto a
# Sluggers donor, in order. (step id, button text, tooltip). Steps without an
# entry in _ADAPT_STEP_OPERATORS only report that they are not implemented.
_ADAPT_TRANSFORM_DESCRIPTION = (
    "Turn, scale (evenly) and move the selected objects together so their meshes stand on the Sluggies "
    "armature they were assigned to: upright, facing its front, head at its model's height. A rough "
    "start for manual fitting")


_ADAPT_STEPS = (
    ('CLEANUP', "Clean Up",
     "Meshes not from a .sluggie (selected, else all): remove smooth/mask modifiers, physics, "
     "loose geometry, empty groups, unused slots. Doubles not merged"),
    ('ARMATURE', "Assign to Armature",
     "Parent meshes not from a .sluggie (selected, else all) to a Sluggies armature you pick, "
     "in place, with Armature modifiers on it"),
    # Hidden for now; SLUGGIES_OT_adapt_transform is kept unregistered. To bring
    # it back, uncomment this entry, its _ADAPT_STEP_OPERATORS entry and its
    # register/unregister lines.
    # ('TRANSFORM', "Scale and Position", _ADAPT_TRANSFORM_DESCRIPTION),
    ('MESHES', "Join or Replace Meshes",
     "Per added mesh: join into the body, replace it, add as rigid submesh, replace or join a "
     "rigid mesh (bat, glove), or ignore"),
    ('WEIGHTS', "Map Weights or Autorig",
     "Map the body's old vertex groups onto the Sluggers bones, or weight it automatically"),
    ('MATERIALS', "Convert Materials",
     "Pick shader mode and specular per new material, convert to Sluggers surfaces with a PNG. "
     "Saved .blend: textures copied to <blend name>_Tex"),
    ('LOWPOLY', "Generate Lowpoly",
     "Copy the High model's meshes to its imported Low (_L_) model: left out, unchanged or "
     "decimated each"),
    # Opens the regular Check Models dialog (its own tooltip shows).
    ('CHECK', "Check For Problems", "Check the models in the scene for problems"),
    # Shown only while the selected model's High and Low are both imported.
    ('EXPORT', "Export (High+Low)",
     "Export the selected model and its imported partner under one name. Visible meshes only; "
     "hidden or deleted originals are left out of the game"),
)


def _report_adapt_summary(op, context, title, lines, warnings=()):
    """*lines* (and *warnings*, marked) in the status bar and a popup."""
    op.report({"WARNING"} if warnings else {"INFO"}, "; ".join(list(lines) + list(warnings)))

    def draw_summary(menu, _context):
        for line in lines:
            menu.layout.label(text=line)
        for line in warnings:
            menu.layout.label(text=line, icon='ERROR')
    if not bpy.app.background:  # a popup crashes a background (no UI) Blender
        context.window_manager.popup_menu(draw_summary, title=title, icon='INFO')
