"""The integrated auto team picker.

``block.py``  the parameter block the tool fills in Dolphin's RAM (layout, the bytes of a matchup, the write order)
``code.py``   the resident hooks in ``main.dol`` that act on it (game option ``team_picker``,
              ``GameOptions/game_options.py``)

The game files carry an empty block: a game started without the tool never picks by itself.
"""
