import re
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, model_validator

from pr_radar.analysis import Bucket, PrView

_FALLBACK_GROUP_ID = "group"
_NOT_ALLOWED_IN_GROUP_ID = re.compile(r"[^a-z0-9]+")


class GroupArea(StrEnum):
    FOCUS = "focus"
    BACK_BURNER = "back_burner"


class PrGroup(BaseModel):
    kind: Literal["group"] = "group"
    id: str
    name: str
    parent_id: str | None = None
    area: GroupArea = GroupArea.FOCUS
    jira_key: str | None = None


class PlacedPr(BaseModel):
    kind: Literal["pr"] = "pr"
    pr_id: str
    parent_id: str | None = None
    area: GroupArea = GroupArea.FOCUS


BoardEntry = Annotated[PrGroup | PlacedPr, Field(discriminator="kind")]


class GroupBoard(BaseModel):
    entries: list[BoardEntry] = []

    @model_validator(mode="before")
    @classmethod
    def _upgrade_first_saved_format(cls, saved: Any) -> Any:
        if not isinstance(saved, dict) or "entries" in saved:
            return saved
        groups = [{**group, "kind": "group"} for group in saved.get("groups", [])]
        placed_prs = [{"kind": "pr", "pr_id": pr_id, "parent_id": group_id} for pr_id, group_id in saved.get("group_by_pr", {}).items()]
        return {"entries": groups + placed_prs}


class NewGroup(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    parent_id: str | None = None
    area: GroupArea = GroupArea.FOCUS
    jira_key: str | None = None


class GroupDetails(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    jira_key: str | None = None


class MoveInto(BaseModel):
    parent_id: str | None = None
    area: GroupArea | None = None


class MoveBefore(BaseModel):
    before_group_id: str | None = None
    before_pr_id: str | None = None

    @model_validator(mode="after")
    def _names_exactly_one_target(self) -> "MoveBefore":
        if (self.before_group_id is None) == (self.before_pr_id is None):
            raise ValueError("Give exactly one of before_group_id and before_pr_id")
        return self


class TreePr(BaseModel):
    kind: Literal["pr"] = "pr"
    id: str
    repo: str
    number: int
    title: str
    bucket: Bucket
    next_action: str


class GroupNode(BaseModel):
    kind: Literal["group"] = "group"
    id: str
    name: str
    jira_key: str | None
    area: GroupArea
    prs: list[TreePr]
    groups: list["GroupNode"]


LaneItem = Annotated[GroupNode | TreePr, Field(discriminator="kind")]


class GroupTree(BaseModel):
    unsorted: list[TreePr]
    focus: list[LaneItem]
    back_burner: list[LaneItem]


class GroupError(Exception):
    pass


class UnknownGroup(GroupError):
    def __init__(self, group_id: str) -> None:
        super().__init__(f"No group with id {group_id!r}")


class UnknownPr(GroupError):
    def __init__(self, pr_id: str) -> None:
        super().__init__(f"No open PR with id {pr_id!r}")


class PrNotPlaced(GroupError):
    def __init__(self, pr_id: str) -> None:
        super().__init__(f"PR {pr_id!r} is Unsorted, so nothing can go before it")


class GroupInsideItself(GroupError):
    def __init__(self, group_id: str) -> None:
        super().__init__(f"Group {group_id!r} cannot go inside itself or one of its own subgroups")


def create_group(board: GroupBoard, new_group: NewGroup) -> PrGroup:
    if new_group.parent_id is not None:
        _find_group(board, new_group.parent_id)
    taken_ids = {group.id for group in _groups_of(board)}
    group = PrGroup(
        id=_new_group_id(new_group.name, taken_ids),
        name=new_group.name.strip(),
        parent_id=new_group.parent_id,
        area=new_group.area,
        jira_key=new_group.jira_key,
    )
    board.entries.append(group)
    return group


def update_group(board: GroupBoard, group_id: str, details: GroupDetails) -> PrGroup:
    group = _find_group(board, group_id)
    group.name = details.name.strip()
    group.jira_key = details.jira_key
    return group


def move_group_into(board: GroupBoard, group_id: str, move: MoveInto) -> PrGroup:
    group = _find_group(board, group_id)
    if move.parent_id is not None and _would_be_inside_itself(board, group_id, move.parent_id):
        raise GroupInsideItself(group_id)
    _put_entry_at_end(board, group, move, area_if_not_given=_area_of(board, group))
    return group


def move_group_before(board: GroupBoard, group_id: str, move: MoveBefore) -> PrGroup:
    group = _find_group(board, group_id)
    next_entry = _find_entry_to_go_before(board, move)
    if next_entry is group:
        return group
    if next_entry.parent_id is not None and _would_be_inside_itself(board, group_id, next_entry.parent_id):
        raise GroupInsideItself(group_id)
    _put_entry_before(board, group, next_entry)
    return group


def delete_group(board: GroupBoard, group_id: str) -> None:
    group = _find_group(board, group_id)
    area = _area_of(board, group)
    subgroups = [entry for entry in _groups_of(board) if entry.parent_id == group_id]
    for subgroup in subgroups:
        subgroup.parent_id = group.parent_id
        subgroup.area = area
        board.entries.remove(subgroup)
    place_of_deleted_group = board.entries.index(group)
    board.entries[place_of_deleted_group : place_of_deleted_group + 1] = subgroups
    board.entries = [entry for entry in board.entries if not (isinstance(entry, PlacedPr) and entry.parent_id == group_id)]


def move_pr_into(board: GroupBoard, pr_id: str, move: MoveInto) -> None:
    placed_pr = _find_placed_pr(board, pr_id)
    if placed_pr is None:
        placed_pr = PlacedPr(pr_id=pr_id)
        area_if_not_given = GroupArea.FOCUS
    else:
        area_if_not_given = _area_of(board, placed_pr)
    _put_entry_at_end(board, placed_pr, move, area_if_not_given)


def move_pr_before(board: GroupBoard, pr_id: str, move: MoveBefore) -> None:
    next_entry = _find_entry_to_go_before(board, move)
    placed_pr = _find_placed_pr(board, pr_id) or PlacedPr(pr_id=pr_id)
    if next_entry is placed_pr:
        return
    _put_entry_before(board, placed_pr, next_entry)


def unplace_pr(board: GroupBoard, pr_id: str) -> None:
    board.entries = [entry for entry in board.entries if not (isinstance(entry, PlacedPr) and entry.pr_id == pr_id)]


def prune_closed_prs_from_groups(board: GroupBoard, views: list[PrView]) -> None:
    open_pr_ids = {view.id for view in views}
    board.entries = [entry for entry in board.entries if not (isinstance(entry, PlacedPr) and entry.pr_id not in open_pr_ids)]


def group_tree(board: GroupBoard, views: list[PrView]) -> GroupTree:
    known_group_ids = {group.id for group in _groups_of(board)}
    placed_pr_by_id = {entry.pr_id: entry for entry in board.entries if isinstance(entry, PlacedPr)}
    view_by_id = {view.id: view for view in views}
    unsorted: list[TreePr] = []
    prs_by_group: dict[str, list[TreePr]] = {}
    for view in views:
        placed_pr = placed_pr_by_id.get(view.id)
        if placed_pr is None or (placed_pr.parent_id is not None and placed_pr.parent_id not in known_group_ids):
            unsorted.append(_tree_pr(view))
        elif placed_pr.parent_id is not None:
            prs_by_group.setdefault(placed_pr.parent_id, []).append(_tree_pr(view))

    def node_of(group: PrGroup, area: GroupArea) -> GroupNode:
        subgroups = [node_of(subgroup, area) for subgroup in _groups_of(board) if subgroup.parent_id == group.id]
        return GroupNode(id=group.id, name=group.name, jira_key=group.jira_key, area=area, prs=prs_by_group.get(group.id, []), groups=subgroups)

    lane_items_by_area: dict[GroupArea, list[GroupNode | TreePr]] = {GroupArea.FOCUS: [], GroupArea.BACK_BURNER: []}
    for entry in board.entries:
        if entry.parent_id is not None:
            continue
        if isinstance(entry, PrGroup):
            lane_items_by_area[entry.area].append(node_of(entry, entry.area))
        elif entry.pr_id in view_by_id:
            lane_items_by_area[entry.area].append(_tree_pr(view_by_id[entry.pr_id]))
    return GroupTree(unsorted=unsorted, focus=lane_items_by_area[GroupArea.FOCUS], back_burner=lane_items_by_area[GroupArea.BACK_BURNER])


def _tree_pr(view: PrView) -> TreePr:
    return TreePr(id=view.id, repo=view.repo, number=view.number, title=view.title, bucket=view.bucket, next_action=view.next_action)


def _groups_of(board: GroupBoard) -> list[PrGroup]:
    return [entry for entry in board.entries if isinstance(entry, PrGroup)]


def _find_group(board: GroupBoard, group_id: str) -> PrGroup:
    for group in _groups_of(board):
        if group.id == group_id:
            return group
    raise UnknownGroup(group_id)


def _find_placed_pr(board: GroupBoard, pr_id: str) -> PlacedPr | None:
    for entry in board.entries:
        if isinstance(entry, PlacedPr) and entry.pr_id == pr_id:
            return entry
    return None


def _find_entry_to_go_before(board: GroupBoard, move: MoveBefore) -> PrGroup | PlacedPr:
    if move.before_group_id is not None:
        return _find_group(board, move.before_group_id)
    placed_pr = _find_placed_pr(board, move.before_pr_id)
    if placed_pr is None:
        raise PrNotPlaced(move.before_pr_id)
    return placed_pr


def _area_of(board: GroupBoard, entry: PrGroup | PlacedPr) -> GroupArea:
    while entry.parent_id is not None:
        entry = _find_group(board, entry.parent_id)
    return entry.area


def _put_entry_at_end(board: GroupBoard, entry: PrGroup | PlacedPr, move: MoveInto, area_if_not_given: GroupArea) -> None:
    if move.parent_id is not None:
        _find_group(board, move.parent_id)
    if entry in board.entries:
        board.entries.remove(entry)
    entry.parent_id = move.parent_id
    entry.area = move.area or area_if_not_given
    board.entries.append(entry)


def _put_entry_before(board: GroupBoard, entry: PrGroup | PlacedPr, next_entry: PrGroup | PlacedPr) -> None:
    entry.area = _area_of(board, next_entry)
    if entry in board.entries:
        board.entries.remove(entry)
    board.entries.insert(board.entries.index(next_entry), entry)
    entry.parent_id = next_entry.parent_id


def _would_be_inside_itself(board: GroupBoard, group_id: str, new_parent_id: str) -> bool:
    parent_id: str | None = new_parent_id
    while parent_id is not None:
        if parent_id == group_id:
            return True
        parent_id = _find_group(board, parent_id).parent_id
    return False


def _new_group_id(name: str, taken_ids: set[str]) -> str:
    readable_id = _NOT_ALLOWED_IN_GROUP_ID.sub("-", name.lower()).strip("-") or _FALLBACK_GROUP_ID
    candidate_id = readable_id
    copy_number = 2
    while candidate_id in taken_ids:
        candidate_id = f"{readable_id}-{copy_number}"
        copy_number += 1
    return candidate_id
