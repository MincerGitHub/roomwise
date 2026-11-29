from dataclasses import dataclass


@dataclass(frozen=True)
class Taxonomy:
    name: str
    classes: tuple[str, ...]
    colors: tuple[tuple[int, int, int], ...]
    wall: int
    door: int
    window: int
    room_ids: tuple[int, ...]

    @property
    def num_classes(self) -> int:
        return len(self.classes)


COARSE = Taxonomy(
    name="coarse", classes=("background", "wall", "room", "door", "window"),
    colors=((255, 255, 255), (38, 38, 38), (129, 199, 235), (236, 112, 99), (88, 214, 141)),
    wall=1, door=3, window=4, room_ids=(2,),
)
