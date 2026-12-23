"""What Calculon shows for side-vim's vim mode: the mode label and the keys."""

import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtGui import QKeyEvent
    from side_vim import Mode, VimMode

# what vim shows at the bottom left; Normal mode shows nothing
LABELS = {
    "insert": "-- INSERT --",
    "visual": "-- VISUAL --",
    "visual line": "-- VISUAL LINE --",
}


def label(mode: Mode) -> str:
    return LABELS.get(mode.value, "")


def mapped_key(event: QKeyEvent, vim: VimMode) -> str | None:
    from side_vim.keys import key_token, map_layout

    key = key_token(event)
    return map_layout(key, vim.layout_map) if key else key


def ctrl(key: str) -> str:
    """A Ctrl key as side-vim reads it: the physical Control key, also on macOS."""
    return f"⌃{key}" if sys.platform == "darwin" else f"Ctrl+{key}"


def previous_word_width(text: str) -> int:
    """How many Qt positions Ctrl+W removes, including trailing blanks."""
    from side_vim import char_class, split_clusters, utf16_len

    start = len(text)
    word_class = 0
    for cluster in reversed(split_clusters(text)):
        kind = char_class(cluster)
        if word_class and kind != word_class:
            break
        start -= len(cluster)
        word_class = kind
    return utf16_len(text[start:])


def key_sections(*, plain_mode: bool = False) -> list[tuple[str, list[tuple[str, str, str]]]]:
    """(section translation key, [(icon, translation key, keys)]) for the shortcuts window.
    It lists the keys side-vim supports, in groups like the app's own shortcuts."""
    hints = [] if plain_mode else [("search", "vim_hint", "K")]
    answer_keys = (
        []
        if plain_mode
        else [("copy", "vim_copy_answer", "y"), ("insert_reference", "reference_answer", "i")]
    )
    return [
        (
            "shortcuts_vim_move",
            [
                ("move", "vim_move", "h j k l, w b e, W B E, 0 ^ $, gg G"),
                ("count", "vim_count", "3w, 5G, 2dd, y3j"),
                ("search", "vim_search", "/ ?, n N"),
                ("scroll", "vim_scroll_line", f"{ctrl('E')}, {ctrl('Y')}"),
                ("scroll", "vim_scroll_half", f"{ctrl('D')}, {ctrl('U')}"),
                ("scroll", "vim_scroll_page", f"{ctrl('F')}, {ctrl('B')}"),
            ],
        ),
        (
            "shortcuts_vim_edit",
            [
                ("operator", "vim_operators", "d c y"),
                ("line", "vim_whole", "dd cc yy, x, D C"),
                ("paste", "vim_paste", "p P, J"),
                ("operator", "vim_replace", "r, 3rx"),
                ("operator", "vim_switch_case", "~, 3~"),
                ("undo", "vim_undo", f"u, {ctrl('R')}"),
            ],
        ),
        (
            "shortcuts_vim_modes",
            [
                ("type", "vim_insert", "i a I A o O"),
                ("delete_back", "vim_insert_delete_word", ctrl("W")),
                ("delete_back", "vim_insert_delete_text", ctrl("U")),
                ("select_all", "vim_select", "v, V"),
                ("edit_selection", "vim_selection", "d c y x p r ~, o"),
                ("edit_selection", "vim_indent", "> <"),
                ("vim", "vim_normal", f"Esc, {ctrl('[')}"),
            ],
        ),
        (
            "tab_spelling" if plain_mode else "shortcuts_vim_spelling",
            [
                *hints,
                ("spell_add", "vim_spell_next", "]s [s"),
                ("spell_add", "vim_spell_suggest", "z="),
                ("spell_add", "vim_spell_add", "zg, zG"),
            ],
        ),
        (
            "shortcuts_vim_sheets",
            [
                ("sheet", "vim_save", ":w, :wq, :q"),
                ("sheet", "vim_sheet_history", f"{ctrl('O')}, {ctrl('I')}"),
                ("sheet", "vim_tabs", "gt, gT"),
                (
                    "sidebar",
                    "vim_panes_plain" if plain_mode else "vim_panes",
                    f"{ctrl('W')} h, {ctrl('W')} l",
                ),
            ],
        ),
        (
            "shortcuts_sidebar" if plain_mode else "shortcuts_vim_lists",
            [
                ("move", "vim_list_move_plain" if plain_mode else "vim_list_move", "j k"),
                ("accept", "vim_list_enter_plain" if plain_mode else "vim_list_enter", "Enter"),
                *answer_keys,
                ("trash", "vim_list_delete", "d"),
                ("restore", "vim_list_restore", "r"),
                ("pin", "vim_list_pin", "p"),
                ("open_directory", "vim_list_show", "o"),
                ("rename", "vim_list_rename", "rn"),
                ("move", "vim_list_relocate", "m"),
            ],
        ),
    ]
