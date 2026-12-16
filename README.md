# Dungeon Arena

A dark-fantasy, turn-based LAN arena game built with Python and Tkinter.

Run `python skyrim_lan_arena.py` to launch the game. Choose a class before
hosting or joining: **Warden** breaks guards, **Ranger** strikes every opponent
with Volley, **Arcanist** casts Frost Lance, and **Duelist** deals bonus damage
with Poison Strike. Each class has different starting resources.

The host can start **Dungeon Co-op** to fight monsters or **Free-for-All** to
battle other joined players. Free-for-All requires at least two players. Select
a living enemy in the combatants list to focus your attacks; otherwise a target
is chosen automatically. Healing in Free-for-All heals only yourself.

Strike costs 20 stamina, Heavy Strike costs 40, and Guard restores up to 30
stamina and 20 magicka while halving incoming damage. The window adapts to
available screen dimensions and can be resized.

## Windows executable

The **Build Windows executable** workflow builds a standalone `DungeonArena.exe`
on Windows. Run it from the Actions tab with **Run workflow**, then download the
`DungeonArena-Windows` artifact from the completed run. The same build also
runs automatically when a version tag is pushed. No Python installation is
required on the Windows machine running the executable.

To run from source, install Python 3 and launch `python skyrim_lan_arena.py`.
