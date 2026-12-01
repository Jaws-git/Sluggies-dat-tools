"""Bench players: up to N extra characters per team who start off the field and can be substituted in during a
match, with a designated hitter. A port of the Slugout 0.8 patcher's bench feature into our pipeline.

* ``layout.py``: ``Layout(n, dh)``, every data-block offset, cursor index and widget constant as a function of
  the bench size, and the data block's initial bytes.
* ``code.py``: the hook code (roster screen, positions screen, match, designated hitter), one ``Asm``.
* ``hooks.py``: the site table (hook words, ``bl`` sites, plain words, pointers) and the stock bytes the code
  rests on.
* ``section.py``: the bench's own DOL section behind the roster data section (``Roster/dol_hammerspace``):
  header, ``detect`` / ``apply`` / ``unhook``.
* ``dat.py``: the ``dt_na.dat`` side (dir 119 file 19 layout nodes and elements; the "Substitute" message of
  dir 121 file 4 through ``Roster/messages``).
* ``carry.py``: survival of roster runs; ``runner.py``: the command line (``start.py --bench``).

Reference: ``_docs/_docs_bench/Bench.md``; user guide ``_docs/BenchGuide.md``.
"""
