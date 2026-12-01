"""The bench players across rebuilds of ``main.dol``: read the settings before, build everything from them after.

A roster run resets ``main.dol`` to ``1_Input`` (the hooks and the section are gone) and rebuilds dir 119 file
19 from stock; the game options rebuild the DOL sections when an option is turned off on a DOL without a roster.
Both call ``detect`` first and ``apply`` afterwards, as for the custom CPU level. The header of the section in
the DOL is the only state.
"""

try:
    from ..Dol import dolfile
    from . import section
except ImportError:
    from Dol import dolfile
    from Bench import section


def detect(image: dolfile.DolImage) -> section.Deployed | None:
    """The deployed bench in ``image``, None when it is off. Raises ``section.BenchError`` when the header cannot
    be read."""
    return section.detect(image)


def apply(image: dolfile.DolImage, dat, deployed: section.Deployed, vanilla: dolfile.DolImage | None, reserved=(),
          input_dat=None) -> list[str]:
    """The DOL and the two ``dt_na.dat`` files after a roster run (``dat``: the output's ``DatFile``; None: the DOL
    alone, with the element ids the header recorded). The layout transform starts from the copies the run just
    built (``from_stock`` False)."""
    if dat is None or vanilla is None:
        log = section.apply_dol(image, deployed.settings, deployed.elements, deployed.message, deployed.owns_layout)
        log.append('bench players: ' + ('dt_na.dat is missing' if dat is None else 'the original main.dol is missing')
                   + ', the select layout and the caption table were not written')
        return log
    return section.apply(image, dat, vanilla, deployed.settings, reserved, input_dat, from_stock=False)


def remove(image: dolfile.DolImage, dat, vanilla: dolfile.DolImage | None) -> list[str]:
    return section.remove(image, dat, vanilla)
