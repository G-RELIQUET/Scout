"""The photos of ``scout demo``: drawings, since its homes do not exist.

An invented listing has invented addresses, such as
``https://photos.example/house/1936/garden/44109-house-3/1``. They hold all that the drawing
needs, and no request is ever made to them: the dashboard shows what ``drawn`` gives instead.
"""

import re
from collections.abc import Iterator
from random import Random
from urllib.parse import quote

from scout.core.listing import Kind

_ADDRESS = re.compile(r"https://photos\.example/(\w+)/(\d+)/([a-z-]+)/([\w-]+)/(\d)")
_ROOMS = 3  # drawn inside, after the front

# The sky, what is far, what is near, the ground.
_LIGHTS = (
    ("#dde8f0", "#c5d5e0", "#aebfcd", "#e8e1d5"),
    ("#f7e6d4", "#eed0b4", "#dcb595", "#efe4d3"),
    ("#e8e3ef", "#d2c9df", "#bbafcd", "#e9e4dd"),
    ("#fbefcf", "#f1d9a4", "#dfbf84", "#f1e7d3"),
    ("#f4dcd5", "#e5bfb4", "#d0a193", "#ece0d8"),
)
_WALLS = ("#fffaf1", "#f3e4cc", "#c8745a", "#eadbc8", "#95a8ba")
_ROOFS = ("#39404f", "#a6503a", "#5d6270", "#74473a")
_ACCENTS = ("#1f5a8c", "#c9472f", "#e2a52b", "#20242c", "#7a4b8c")
_LEAVES = ("#d98c42", "#b85a3c", "#e3b24c", "#74839a", "#3d4c62")
_GLASS, _FRAME, _SHADE, _LINE = "#4b5b70", "#fffdf8", "#00000014", "#2a2f3a"


def addresses(kind: Kind, year: int, *, garden: bool, pool: bool, name: str) -> tuple[str, ...]:
    """Those of one listing: its front, then its rooms. ``name`` makes it unlike the others."""
    around = "pool" if pool else "garden" if garden else "street"
    inside = _ROOMS if kind in (Kind.HOUSE, Kind.APARTMENT) else 0
    return tuple(
        f"https://photos.example/{kind}/{year}/{around}/{name}/{rank}" for rank in range(1 + inside)
    )


def drawn(address: str) -> str:
    """What the page shows for an address: the drawing itself, as an SVG image. Always the same
    for the same address. An address from elsewhere is given back as it is."""
    found = _ADDRESS.fullmatch(address)
    if not found:
        return address
    kind, year, around, name, rank = found.groups()
    scene = _Scene(Random(f"{name} photo"), int(year), around)  # noqa: S311, nothing secret
    rooms = (scene.living_room, scene.kitchen, scene.bedroom)
    fronts = {Kind.LAND: scene.land, Kind.HOUSE: scene.house}
    draw = rooms[int(rank) - 1] if int(rank) else fronts.get(Kind(kind), scene.block)
    head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 600">'
    return "data:image/svg+xml," + quote(f"{head}{''.join(draw())}</svg>", safe="/:= ")


def _box(x: float, y: float, width: float, height: float, fill: str, round_: float = 0) -> str:
    return (
        f'<rect x="{x:g}" y="{y:g}" width="{width:g}" height="{height:g}" rx="{round_:g}"'
        f' fill="{fill}"/>'
    )


def _shape(fill: str, *points: tuple[float, float]) -> str:
    return f'<path fill="{fill}" d="M{"L".join(f"{x:g} {y:g}" for x, y in points)}Z"/>'


def _disc(x: float, y: float, radius: float, fill: str) -> str:
    return f'<circle cx="{x:g}" cy="{y:g}" r="{radius:g}" fill="{fill}"/>'


def _line(width: float, *points: tuple[float, float], fill: str = _LINE) -> str:
    path = "L".join(f"{x:g} {y:g}" for x, y in points)
    return (
        f'<path d="M{path}" fill="none" stroke="{fill}" stroke-width="{width:g}"'
        ' stroke-linecap="round" stroke-linejoin="round"/>'
    )


class _Scene:
    """One home, in one light. Each method gives the shapes of a drawing of 800 by 600."""

    def __init__(self, dice: Random, year: int, around: str) -> None:
        self._dice = dice
        self._year = year
        self._around = around
        self._sky, self._far, self._near, self._ground = dice.choice(_LIGHTS)
        self._wall, self._roof = dice.choice(_WALLS), dice.choice(_ROOFS)
        self._accent, self._leaf = dice.choice(_ACCENTS), dice.choice(_LEAVES)
        self._left = dice.random() < 0.5  # the sun and the tall tree, one on each side

    # Outside.

    def house(self) -> Iterator[str]:
        yield from self._landscape()
        yield from self._tree(110 if not self._left else 690, 470, 1.25)
        fronts = ((1900, self._farm), (1930, self._town_house), (1945, self._gable))
        later = ((1990, self._bungalow), (2010, self._two_wings), (9999, self._cubes))
        yield from next(front for until, front in fronts + later if self._year < until)()
        yield from self._foreground()

    def block(self) -> Iterator[str]:
        """An apartment in its building, with a light on, or the building itself."""
        yield from self._landscape()
        yield _box(60, 250, 150, 250, self._near) + _box(610, 210, 130, 290, self._near)
        yield _box(200, 80, 400, 420, self._wall) + _box(188, 68, 424, 22, self._roof, 4)
        lit = self._dice.randrange(12)
        for spot in range(12):
            x, y = 232 + 90 * (spot % 4), 118 + 96 * (spot // 4)
            yield self._window(x, y, 62, 62, "#ffd777" if spot == lit else _GLASS)
            yield _box(x - 8, y + 58, 78, 5, _LINE) + _box(x - 4, y + 44, 70, 16, "#2a2f3a55")
        yield _box(200, 400, 400, 100, self._near) + self._window(232, 420, 150, 70)
        for stripe in range(6):
            yield _box(226 + 27 * stripe, 404, 27, 20, self._accent if stripe % 2 else _FRAME)
        yield _box(470, 414, 64, 86, self._accent, 4) + _disc(522, 460, 4, _FRAME)
        yield _box(0, 500, 800, 100, self._ground) + _box(0, 500, 800, 10, _SHADE)
        yield from self._tree(120, 520, 1)
        yield from self._tree(676, 520, 0.8)

    def land(self) -> Iterator[str]:
        yield from self._landscape()
        yield _shape(self._ground, (0, 400), (800, 370), (800, 600), (0, 600))
        corners = ((170, 430), (610, 415), (720, 540), (90, 560))
        yield _shape("#ffffff66", *corners)
        for row in range(1, 6):
            side = row / 6
            low, high = 90 + 630 * side, 170 + 440 * side
            yield _line(3, (high, 430 - 15 * side), (low, 560 - 20 * side), fill=self._far)
        yield _line(3, *corners, corners[0], fill=self._accent)
        for x, y in corners:
            yield _box(x - 5, y - 34, 10, 44, self._roof, 2) + _box(x - 5, y - 34, 10, 10, _FRAME)
        yield _box(384, 330, 8, 130, _LINE) + _box(326, 300, 124, 66, _FRAME, 8)
        yield _box(342, 318, 92, 9, self._accent, 4) + _box(342, 338, 60, 9, self._near, 4)
        yield from self._tree(700 if self._left else 80, 410, 0.9)

    def _landscape(self) -> Iterator[str]:
        sun = 170 if self._left else 640
        yield _box(0, 0, 800, 600, self._sky) + _disc(sun, 130, 46, "#fffdf5")
        cloud, white = 520 if self._left else 150, "#ffffffb0"
        yield _box(cloud, 96, 130, 26, white, 13) + _box(cloud + 34, 76, 70, 30, white, 15)
        for fill, height, shift in ((self._far, 330, 0), (self._near, 385, 260)):
            top = height - self._dice.randrange(40)
            yield (
                f'<path fill="{fill}" d="M0 {height}Q{160 + shift} {top - 70} {400 + shift / 2:g}'
                f' {height}T800 {top}V600H0Z"/>'
            )

    def _foreground(self) -> Iterator[str]:
        yield _box(0, 470, 800, 130, self._ground) + _box(0, 470, 800, 8, _SHADE)
        yield _shape("#ffffff80", (370, 470), (430, 470), (500, 600), (300, 600))
        if self._around == "street":
            yield _box(0, 548, 800, 52, "#8b8f98") + _box(0, 542, 800, 8, "#ffffffa0")
            for dash in range(5):
                yield _box(40 + 170 * dash, 572, 70, 6, "#ffffffb0")
            return
        if self._around == "pool":
            yield _shape(_FRAME, (60, 508), (300, 508), (268, 584), (10, 584))
            yield _shape("#7fc0d8", (72, 515), (286, 515), (258, 576), (26, 576))
            yield _line(3, (90, 535), (140, 535), fill="#ffffffa0")
            yield _line(3, (170, 556), (230, 556), fill="#ffffffa0")
        else:
            yield from self._tree(56, 545, 0.55)
        for x in (560, 618, 676, 734):
            yield _disc(x, 500, 28, self._leaf) + _disc(x + 14, 492, 5, _FRAME)
        yield _box(530, 500, 240, 34, self._ground)

    def _tree(self, x: float, ground: float, size: float) -> Iterator[str]:
        yield _box(x - 6 * size, ground - 110 * size, 12 * size, 110 * size, "#6b5348", 3)
        for dx, dy, radius in ((0, -170, 62), (-40, -128, 44), (42, -122, 46)):
            yield _disc(x + dx * size, ground + dy * size, radius * size, self._leaf)
        yield _disc(x - 18 * size, ground - 186 * size, 26 * size, "#ffffff26")

    def _window(self, x: float, y: float, width: float, height: float, glass: str = _GLASS) -> str:
        return (
            _box(x - 5, y - 5, width + 10, height + 10, _FRAME, 3)
            + _box(x, y, width, height, glass)
            + _shape("#ffffff2e", (x, y), (x + width * 0.6, y), (x, y + height * 0.8))
            + _box(x + width / 2 - 2, y, 4, height, _FRAME)
        )

    def _shutters(self, x: float, y: float, width: float, height: float) -> str:
        """A window between its shutters."""
        side = width * 0.45
        return (
            _box(x - side - 8, y - 3, side, height + 6, self._accent, 2)
            + _box(x + width + 8, y - 3, side, height + 6, self._accent, 2)
            + self._window(x, y, width, height)
        )

    def _door(self, x: float, y: float, width: float = 56) -> str:
        """Down to the ground, which is always at the same height."""
        return (
            _box(x - 6, y - 6, width + 12, 476 - y, _FRAME, 3)
            + _box(x, y, width, 470 - y, self._accent, 2)
            + _box(x + 12, y + 14, width - 24, 26, "#ffffff40", 2)
            + _disc(x + width - 10, (y + 480) / 2, 4, _FRAME)
        )

    def _farm(self) -> Iterator[str]:
        yield _box(196, 190, 34, 70, self._wall) + _box(570, 190, 34, 70, self._wall)
        yield _box(120, 320, 560, 150, self._wall)
        yield _shape(self._roof, (96, 326), (160, 222), (640, 222), (704, 326))
        for x in (242, 492):
            front = ((x, 318), (x, 274), (x + 33, 246), (x + 66, 274), (x + 66, 318))
            yield _shape(self._wall, *front) + self._window(x + 16, 276, 34, 34)
            yield _line(7, (x - 10, 278), (x + 33, 244), (x + 76, 278))
        yield from (self._shutters(x, 362, 40, 58) for x in (182, 290, 474, 582))
        yield self._door(372, 362)

    def _town_house(self) -> Iterator[str]:
        yield _box(60, 270, 200, 200, self._near) + _box(540, 246, 210, 224, self._near)
        yield _shape(self._far, (44, 270), (90, 220), (260, 220), (260, 270))
        yield _shape(self._far, (540, 246), (540, 196), (706, 196), (766, 246))
        yield _box(250, 176, 300, 294, self._wall) + _box(250, 316, 300, 8, _SHADE)
        yield _shape(self._roof, (232, 180), (268, 96), (532, 96), (568, 180))
        yield _box(486, 62, 34, 60, self._wall) + _box(480, 56, 46, 10, self._roof, 2)
        for x in (300, 460):
            yield self._window(x, 118, 40, 44)
            yield self._shutters(x, 214, 42, 74) + self._shutters(x, 354, 42, 74)
        yield self._window(380, 214, 42, 74) + _box(362, 286, 78, 6, _LINE)
        yield self._door(372, 350)

    def _gable(self) -> Iterator[str]:
        yield _box(400, 282, 240, 188, self._wall)
        yield _shape(self._roof, (380, 290), (420, 190), (610, 190), (664, 290))
        yield _box(570, 146, 34, 80, self._wall) + _box(564, 140, 46, 10, self._roof, 2)
        yield _shape(self._wall, (180, 470), (180, 250), (300, 112), (420, 250), (420, 470))
        yield _line(18, (164, 262), (300, 106), (436, 262), fill=self._roof)
        yield _box(180, 300, 460, 9, _FRAME) + self._window(274, 208, 52, 64)
        yield _shape(_FRAME, (212, 340), (388, 340), (372, 452), (228, 452))
        yield from (self._window(x, 350, 34, 88) for x in (242, 283, 324))
        yield self._door(470, 356) + self._window(566, 356, 44, 58)
        yield _line(8, (452, 346), (498, 320), (544, 346), fill=self._roof)

    def _bungalow(self) -> Iterator[str]:
        yield _box(486, 172, 32, 70, self._wall) + _box(480, 166, 44, 10, self._roof, 2)
        yield _box(150, 316, 500, 154, self._wall) + _box(150, 430, 500, 40, _SHADE)
        yield _shape(self._roof, (116, 324), (262, 206), (538, 206), (684, 324))
        yield self._window(196, 354, 128, 66) + self._door(372, 354)
        yield _box(470, 366, 146, 104, _FRAME, 4)
        yield from (_box(480, 378 + 23 * slat, 126, 17, self._near, 2) for slat in range(4))

    def _two_wings(self) -> Iterator[str]:
        yield _box(440, 330, 220, 140, self._wall)
        yield _shape(self._roof, (430, 336), (452, 270), (650, 270), (684, 336))
        yield _shape(self._wall, (190, 470), (190, 262), (328, 148), (466, 262), (466, 470))
        yield _line(16, (172, 274), (328, 142), (484, 274), fill=self._roof)
        yield self._window(296, 220, 64, 62) + self._window(222, 356, 118, 76)
        yield self._door(376, 356) + self._window(520, 364, 96, 60)

    def _cubes(self) -> Iterator[str]:
        yield _box(170, 316, 330, 154, _FRAME) + _box(164, 306, 342, 14, self._roof, 2)
        yield _box(312, 178, 330, 134, "#c99a63") + _box(306, 168, 342, 14, self._roof, 2)
        yield from (_box(312, 196 + 22 * slat, 330, 3, "#0000001f") for slat in range(6))
        yield _box(500, 312, 142, 158, self._near) + _box(500, 312, 142, 12, _SHADE)
        yield self._window(204, 346, 140, 118) + self._window(360, 206, 120, 74)
        yield self._window(540, 206, 60, 74) + self._door(384, 354, 62)
        yield self._window(536, 356, 74, 60)

    # Inside.

    def _room(self, floor: int = 440) -> Iterator[str]:
        yield _box(0, 0, 800, 600, self._sky) + _box(0, floor, 800, 600 - floor, "#c9a27a")
        yield from (_box(0, floor + 34 * plank, 800, 2, "#0000001a") for plank in range(1, 5))
        yield _box(0, floor - 12, 800, 12, _FRAME)

    def _view(self, x: float, y: float, width: float, height: float) -> str:
        """A window seen from inside, with what is outside."""
        return (
            _box(x - 10, y - 10, width + 20, height + 20, _FRAME, 3)
            + _box(x, y, width, height, "#f2f7fa")
            + _disc(x + width * 0.72, y + height * 0.28, 18, "#ffe3a1")
            + _box(x, y + height * 0.66, width, height * 0.34, self._leaf)
            + _box(x + width / 2 - 3, y, 6, height, _FRAME)
        )

    def _lamp(self, x: float, drop: float) -> str:
        shade = ((x - 9, drop), (x + 9, drop), (x + 34, drop + 40), (x - 34, drop + 40))
        return _line(3, (x, 0), (x, drop)) + _shape(self._accent, *shade)

    def living_room(self) -> Iterator[str]:
        yield from self._room()
        yield self._view(90, 96, 240, 214) + _box(56, 72, 308, 8, _LINE, 4)
        yield _box(62, 78, 44, 300, "#ffffffc0", 6) + _box(314, 78, 44, 300, "#ffffffc0", 6)
        yield _box(470, 110, 110, 140, _FRAME, 3) + _box(484, 124, 82, 112, self._near)
        yield _disc(525, 172, 24, self._accent) + _box(606, 146, 90, 104, _FRAME, 3)
        yield _shape(self._leaf, (620, 236), (651, 176), (682, 236))
        yield f'<ellipse cx="430" cy="530" rx="300" ry="44" fill="{_FRAME}" opacity=".75"/>'
        yield _box(400, 322, 330, 116, self._roof, 26) + _box(380, 372, 370, 92, self._roof, 24)
        yield _box(412, 380, 150, 46, "#ffffff24", 12) + _box(568, 380, 150, 46, "#ffffff24", 12)
        yield _box(436, 340, 62, 58, self._accent, 12) + _box(640, 340, 62, 58, _FRAME, 12)
        yield _line(6, (402, 464), (402, 486)) + _line(6, (728, 464), (728, 486))
        yield _box(238, 470, 150, 12, _LINE, 6) + _line(5, (256, 482), (246, 528))
        yield _line(5, (370, 482), (380, 528)) + _box(290, 446, 34, 24, self._accent, 5)
        yield _box(110, 400, 56, 60, _FRAME, 8)
        for x, y in ((94, 318), (138, 296), (182, 326)):
            yield _line(5, (138, 404), (x, y), fill=self._leaf) + _disc(x, y, 20, self._leaf)

    def kitchen(self) -> Iterator[str]:
        yield from self._room(470)
        yield self._view(300, 120, 200, 150)
        for x in (70, 176, 530, 636):
            yield _box(x, 96, 100, 130, self._wall, 4) + _box(x + 84, 196, 6, 20, _LINE, 3)
        yield _box(60, 330, 690, 16, _FRAME, 3)
        for x in range(70, 700, 112):
            yield _box(x, 350, 106, 120, self._roof, 4) + _box(x + 34, 364, 38, 5, _FRAME, 2)
        yield _line(7, (386, 330), (386, 290), (414, 290), (414, 304))
        yield _box(112, 292, 44, 38, self._accent, 6) + _box(170, 302, 30, 28, _FRAME, 4)
        yield _box(566, 300, 90, 30, _LINE, 6) + _disc(610, 292, 6, _LINE)
        yield self._lamp(250, 60) + self._lamp(550, 60)
        yield _box(210, 492, 380, 18, "#7d5a40", 6)
        yield _line(8, (236, 510), (226, 584)) + _line(8, (564, 510), (574, 584))
        yield _disc(400, 480, 22, self._leaf) + _box(372, 482, 56, 12, _FRAME, 6)

    def bedroom(self) -> Iterator[str]:
        yield from self._room(450)
        yield self._view(80, 110, 150, 210)
        yield _box(318, 236, 360, 170, self._roof, 16) + _box(302, 350, 392, 120, _FRAME, 18)
        yield _box(302, 392, 392, 110, self._accent, 18) + _box(302, 392, 392, 24, "#ffffff40", 12)
        yield _box(336, 316, 140, 60, _FRAME, 16) + _box(520, 316, 140, 60, _FRAME, 16)
        yield _box(336, 362, 140, 8, _SHADE, 4) + _box(520, 362, 140, 8, _SHADE, 4)
        yield _box(420, 92, 156, 96, _FRAME, 3) + _box(432, 104, 132, 72, self._near)
        yield _shape(self._leaf, (432, 176), (478, 124), (520, 176))
        yield _disc(540, 122, 10, "#ffe3a1")
        yield _box(242, 392, 50, 84, "#7d5a40", 4) + _box(704, 392, 50, 84, "#7d5a40", 4)
        for x in (267, 729):
            yield _line(5, (x, 392), (x, 358))
            yield _shape("#ffe9b8", (x - 14, 322), (x + 14, 322), (x + 24, 360), (x - 24, 360))
