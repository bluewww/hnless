# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 bluewww

"""Themes, and the colors used to draw stories and comments."""

from __future__ import annotations

from dataclasses import dataclass

from rich.style import Style
from textual.color import Color, ColorParseError
from textual.theme import Theme

HACKER_NEWS = Theme(
    name="hacker-news",
    primary="#FF6600",
    secondary="#C2662D",
    accent="#FF8A3D",
    foreground="#E8E4DE",
    background="#15130F",
    surface="#1C1915",
    panel="#2A251F",
    success="#8BBF73",
    warning="#E8B85C",
    error="#E2705F",
    dark=True,
)

HACKER_NEWS_LIGHT = Theme(
    name="hacker-news-light",
    primary="#FF6600",
    secondary="#828282",
    accent="#C94F00",
    foreground="#1A1A1A",
    background="#F6F6EF",
    surface="#F6F6EF",
    panel="#E9E6DA",
    success="#3D7A2A",
    warning="#9A6700",
    error="#B3261E",
    dark=False,
)

THEMES = (HACKER_NEWS, HACKER_NEWS_LIGHT)


def _style(
    variables: dict[str, str], name: str, *, bold: bool = False, underline: bool = False
) -> Style:
    try:
        color = Color.parse(variables[name]).rich_color
    except (KeyError, ColorParseError):
        color = None
    return Style(color=color, bold=bold, underline=underline)


@dataclass(frozen=True, slots=True)
class Palette:
    """Rich styles taken from the current Textual theme."""

    title: Style
    title_read: Style
    meta: Style
    accent: Style
    link: Style
    new: Style
    author: Style
    op: Style
    gutters: tuple[Style, ...]

    @classmethod
    def from_variables(cls, variables: dict[str, str]) -> Palette:
        # Different colors, so nearby depths are easy to tell apart.
        gutter_names = (
            "text-primary",
            "text-success",
            "text-warning",
            "text-error",
            "text-secondary",
            "text-accent",
        )
        return cls(
            title=Style(bold=True),
            title_read=Style(dim=True),
            meta=Style(dim=True),
            accent=_style(variables, "primary", bold=True),
            link=_style(variables, "text-primary", underline=True),
            new=_style(variables, "text-success", bold=True),
            author=_style(variables, "text-secondary", bold=True),
            op=_style(variables, "primary", bold=True),
            gutters=tuple(_style(variables, name) for name in gutter_names),
        )
