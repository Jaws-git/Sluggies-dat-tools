"""Added team captains: a longer captain table in ``main.dol``, so a character that is not one of the game's
twelve captains can hold a captain index of its own (12 and up).

``table.py``   the DOL side: the moved table, the borrow table and its hooks, ``detect`` / ``apply`` / ``unhook``
``carry.py``   roster runs and the game options' section rebuild keep the added captains
``runner.py``  the command line (``start.py --captains ...``) and the GUI's write

Data tables only: the captain select screen is not changed and offers the game's twelve captains. An added
captain is reached by writing its index into the match settings, which the auto team picker does.
"""
