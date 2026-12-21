"""HUD widget contract. Owned by the orchestrator."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import tzinfo
from pathlib import Path
from typing import Any

from PIL import Image

from gpxflyover.models import FrameState, Metrics, Photo, Track

RGBA = tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class Box:
    """Pixel rectangle in the output image."""

    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True, slots=True)
class Theme:
    font_regular: Path | None
    font_bold: Path | None
    scale: float = 1.0  # min(width, height) / 1080
    text: RGBA = (255, 255, 255, 255)
    muted: RGBA = (255, 255, 255, 170)
    panel: RGBA = (12, 16, 22, 150)
    accent: RGBA = (255, 107, 53, 255)
    track_rest: RGBA = (255, 255, 255, 120)
    shadow: RGBA = (0, 0, 0, 110)
    corner_radius: int = 16  # px at scale 1.0
    padding: int = 18  # px at scale 1.0

    def px(self, value: float) -> int:
        """Scale a size given for a 1080 px short side to this video."""
        return max(1, round(value * self.scale))


@dataclass(slots=True)
class HudContext:
    width: int
    height: int
    track: Track
    metrics: Metrics
    theme: Theme
    units: str  # "metric" | "imperial"
    speed_mode: str  # resolved: "pace" | "speed"
    cadence_multiplier: float  # 2.0 for running/walking/hiking, else 1.0
    hr_max: float | None
    title: str | None
    subtitle: str | None
    tz: tzinfo | None
    photos: list[Photo] = field(default_factory=list)
    stats: list[str] = field(default_factory=list)  # metric keys to show, in order


class Widget(ABC):
    """A HUD element confined to `box`. prepare() is called once, draw() once per frame."""

    name: str = "widget"

    def __init__(self, box: Box, options: dict[str, Any] | None = None) -> None:
        self.box = box
        self.options = dict(options or {})

    @abstractmethod
    def prepare(self, ctx: HudContext) -> None:
        """Pre-render static parts (panel background, labels, base curves) and keep ctx."""

    @abstractmethod
    def draw(self, canvas: Image.Image, state: FrameState) -> None:
        """Draw onto `canvas` (RGBA, full video size) inside self.box. Typical cost < 5 ms."""
