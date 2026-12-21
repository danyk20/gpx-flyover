"""Stats tiles widget (WP-10). Options: columns=2, tile_h=92, gap=10, max_keys=None."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from gpxflyover.hud.base import RGBA, HudContext, Theme, Widget
from gpxflyover.hud.fonts import get_font
from gpxflyover.hud.theme import HR_ZONE_COLORS, rounded_panel
from gpxflyover.hud.units import (
    format_cadence,
    format_clock,
    format_distance,
    format_duration,
    format_elevation,
    format_grade,
    format_hr,
    format_pace,
    format_power,
    format_speed,
    format_temp,
    format_vspeed,
    hr_zone,
)
from gpxflyover.models import FrameState

_Font = ImageFont.FreeTypeFont | ImageFont.ImageFont
_LABELS: dict[str, str] = {
    "pace": "PACE",
    "speed": "SPEED",
    "hr": "HEART RATE",
    "altitude": "ALTITUDE",
    "distance": "DISTANCE",
    "elapsed": "TIME",
    "clock": "CLOCK",
    "gain": "ASCENT",
    "grade": "GRADIENT",
    "cadence": "CADENCE",
    "vspeed": "VERT. SPEED",
    "power": "POWER",
    "temp": "TEMP",
}
_ELEVATION_KEYS = frozenset({"altitude", "gain", "grade", "vspeed"})
_SENSOR_FOR_KEY: dict[str, str] = {"hr": "hr", "cadence": "cad", "power": "power", "temp": "temp"}
_SPEED_ALIASES = frozenset({"pace", "speed"})
_VALUE_PX = 44
_UNIT_PX = 20
_LABEL_PX = 17
_INNER_PAD_PX = 14
_UNIT_GAP_PX = 6
_BAR_PX = 6
_BAR_GAP_PX = 6
_BASELINE_FROM_BOTTOM_PX = 21
_SHADOW: RGBA = (0, 0, 0, 140)
_SHADOW_OFFSET_PX = 2


@dataclass(slots=True)
class _Tile:
    key: str
    x: int  # box-relative
    y: int
    w: int
    h: int


def _select_keys(ctx: HudContext, max_keys: int | None) -> list[str]:
    """Rendered keys in display order: duplicates dropped, unavailable data hidden, then max_keys applied."""
    if ctx.speed_mode not in _SPEED_ALIASES:
        raise ValueError(f"speed_mode must be 'pace' or 'speed', got {ctx.speed_mode!r}")
    sensors = ctx.track.sensors
    has_elevation = bool(np.any(np.isfinite(ctx.metrics.ele_m)))
    keys: list[str] = []
    for raw in ctx.stats:
        if raw not in _LABELS:
            raise ValueError(f"unknown stats key {raw!r}; expected one of {sorted(_LABELS)}")
        key = ctx.speed_mode if raw in _SPEED_ALIASES else raw
        if key in keys:
            continue
        if key in _SPEED_ALIASES and not ctx.track.has_time:
            continue
        if key in _SENSOR_FOR_KEY and _SENSOR_FOR_KEY[key] not in sensors:
            continue
        if key in _ELEVATION_KEYS and not has_elevation:
            continue
        keys.append(key)
    if max_keys is not None:
        if max_keys < 0:
            raise ValueError(f"max_keys must be >= 0, got {max_keys}")
        keys = keys[:max_keys]
    return keys


def _sensor(state: FrameState, key: str) -> float:
    return state.sensors.get(key, math.nan)


def _tile_text(key: str, state: FrameState, ctx: HudContext) -> tuple[str, str]:
    """(value, unit) for one tile at this frame; every number goes through hud.units."""
    units = ctx.units
    if key == "pace":
        return format_pace(state.speed_mps, units)
    if key == "speed":
        return format_speed(state.speed_mps, units)
    if key == "hr":
        return format_hr(_sensor(state, "hr"))
    if key == "altitude":
        return format_elevation(state.ele_m, units)
    if key == "distance":
        return format_distance(state.dist_m, units)
    if key == "elapsed":
        return format_duration(state.track_time_s), ""
    if key == "clock":
        return format_clock(state.utc, ctx.tz), ""
    if key == "gain":
        return format_elevation(state.gain_m, units)
    if key == "grade":
        return format_grade(state.grade_pct)
    if key == "cadence":
        return format_cadence(_sensor(state, "cad"), ctx.cadence_multiplier)
    if key == "vspeed":
        return format_vspeed(state.vspeed_m_per_h, units)
    if key == "power":
        return format_power(_sensor(state, "power"))
    if key == "temp":
        return format_temp(_sensor(state, "temp"), units)
    raise ValueError(f"no value for stats key {key!r}")


class StatsWidget(Widget):
    """Grid of metric tiles (distance, pace, elevation, heart rate ...)."""

    name = "stats"

    def prepare(self, ctx: HudContext) -> None:
        self._ctx = ctx
        columns = int(self.options.get("columns", 2))
        if columns < 1:
            raise ValueError(f"columns must be >= 1, got {columns}")
        theme = ctx.theme
        box = self.box
        max_keys = self.options.get("max_keys")
        self.keys = _select_keys(ctx, None if max_keys is None else int(max_keys))
        gap = theme.px(float(self.options.get("gap", 10)))
        rows = math.ceil(len(self.keys) / columns)
        tile_w = max(1, (box.w - (columns - 1) * gap) // columns)
        tile_h = theme.px(float(self.options.get("tile_h", 92)))
        if rows:
            tile_h = max(1, min(tile_h, (box.h - (rows - 1) * gap) // rows))

        self._hr_max = self._resolve_hr_max(ctx)
        self._tiles: list[_Tile] = []
        cache = Image.new("RGBA", (box.w, box.h), (0, 0, 0, 0))
        label_font = get_font(theme.font_regular, theme.px(_LABEL_PX))
        pad = theme.px(_INNER_PAD_PX)
        for i, key in enumerate(self.keys):
            x = (i % columns) * (tile_w + gap)
            y = (i // columns) * (tile_h + gap)
            self._tiles.append(_Tile(key, x, y, tile_w, tile_h))
            cache.alpha_composite(rounded_panel((tile_w, tile_h), theme), dest=(x, y))
            if key != "hr":  # the heart-rate label changes with the zone and is drawn per frame
                draw = ImageDraw.Draw(cache)
                draw.text((x + pad, y + pad), _LABELS[key], font=label_font, fill=theme.muted, anchor="la")
        self._cache = cache

    @staticmethod
    def _resolve_hr_max(ctx: HudContext) -> float | None:
        if ctx.hr_max is not None:
            return ctx.hr_max
        hr = ctx.track.sensors.get("hr")
        if hr is None or not np.any(np.isfinite(hr)):
            return None
        return max(190.0, float(np.nanmax(hr)))

    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        theme = self._ctx.theme
        box = self.box
        canvas.alpha_composite(self._cache, dest=(box.x, box.y))
        value_font = get_font(theme.font_bold, theme.px(_VALUE_PX))
        unit_font = get_font(theme.font_regular, theme.px(_UNIT_PX))
        label_font = get_font(theme.font_regular, theme.px(_LABEL_PX))
        pad = theme.px(_INNER_PAD_PX)
        for tile in self._tiles:
            layer = Image.new("RGBA", (tile.w, tile.h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(layer)
            # one baseline for every tile, leaving room under the value for the heart-rate bar
            baseline = tile.h - theme.px(_BASELINE_FROM_BOTTOM_PX)
            if tile.key == "hr":
                bpm = _sensor(state, "hr")
                zone = hr_zone(bpm, self._hr_max)
                bar_h = theme.px(_BAR_PX)
                bar_top = baseline + theme.px(_BAR_GAP_PX)
                draw.rounded_rectangle(
                    (pad, bar_top, tile.w - pad - 1, bar_top + bar_h - 1),
                    radius=max(1, bar_h // 2),
                    fill=HR_ZONE_COLORS[zone],
                )
                label = f"{_LABELS['hr']} · Z{zone}" if zone > 0 else _LABELS["hr"]
                _shadowed_text(draw, (pad, pad), label, label_font, theme.muted, "la", theme)
            value, unit = _tile_text(tile.key, state, self._ctx)
            _shadowed_text(draw, (pad, baseline), value, value_font, theme.text, "ls", theme)
            if unit:
                x_unit = pad + round(value_font.getlength(value)) + theme.px(_UNIT_GAP_PX)
                draw.text((x_unit, baseline), unit, font=unit_font, fill=theme.muted, anchor="ls")
            canvas.alpha_composite(layer, dest=(box.x + tile.x, box.y + tile.y))


def _shadowed_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: _Font,
    fill: RGBA,
    anchor: str,
    theme: Theme,
) -> None:
    """Text with the shared legibility shadow: offset copy in black first, then the real colour."""
    x, y = xy
    offset = theme.px(_SHADOW_OFFSET_PX)
    draw.text((x + offset, y + offset), text, font=font, fill=_SHADOW, anchor=anchor)
    draw.text((x, y), text, font=font, fill=fill, anchor=anchor)
