"""JARVIS modes: normal, game, school, work, night (and your own).

A mode says where JARVIS' notifications go (PC, iPhone, both, a summary later, or nowhere).
Game mode turns on by itself when a game you marked starts, and also makes room on the PC
for it (local model out of VRAM, High performance power plan, game priority, ...); all of
it is put back when the game ends. See MODES_NAVOD.md.
"""
from .manager import ModeManager, label  # noqa: F401
from .notify import CATEGORIES  # noqa: F401

TASK = "jarvis-mode"
TASK_NOTE = (' The AI assistant also has notification modes (game, school, work, night, normal) with the task "jarvis-mode": '
             'use it when the user switches a mode ("jsem ve škole do 14:30", "herní režim", "vypni režim"), asks which '
             'mode is on, or marks/unmarks a program (.exe) as a game. Put the user\'s words into args "text".')
