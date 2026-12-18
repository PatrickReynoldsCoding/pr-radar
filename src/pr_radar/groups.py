import re
from enum import StrEnum

from pydantic import BaseModel, Field

from pr_radar.analysis import Bucket, PrView

_FALLBACK_GROUP_ID = "group"
_NOT_ALLOWED_IN_GROUP_ID = re.compile(r"[^a-z0-9]+")


class GroupArea(StrEnum):
    FOCUS = "focus"
    BACK_BURNER = "back_burner"


class PrGroup(BaseModel):
    id: str
    name: str
    parent_id: str | None = None
    area: GroupArea = GroupArea.FOCUS
    jira_key: str | None = None


class GroupBoard(BaseModel):
    groups: list[PrGroup] = []
    group_by_pr: dict[str, str] = {}


class NewGroup(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    parent_id: str | None = None
    area: GroupArea = GroupArea.FOCUS
    jira_key: str | None = None


class GroupDetails(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    jira_key: str | None = None


class MoveGroupInto(BaseModel):
    parent_id: str | None = None
    area: GroupArea | None = None


class MoveGroupBefore(BaseModel):
    before_id: str


class PrPlacement(BaseModel):
    group_id: str | None


class TreePr(BaseModel):
    id: str
    repo: str
    number: int
    title: str
    bucket: Bucket
    next_action: str


class GroupNode(BaseModel):
    id: str
    name: str
    jira_key: str | None
    area: GroupArea
    prs: list[TreePr]
    groups: list["GroupNode"]


class GroupTree(BaseModel):
    unsorted: list[TreePr]
    focus: list[GroupNode]
    back_burner: list[GroupNode]


class GroupError(Exception):
    pass


class UnknownGroup(GroupError):
    def __init__(self, group_id: str) -> None:
        super().__init__(f"No group with id {group_id!r}")


class UnknownPr(GroupError):
    def __init__(self, pr_id: str) -> None:
        super().__init__(f"No open PR with id {pr_id!r}")


class GroupInsideItself(GroupError):
    def __init__(self, group_id: str) -> None:
        super().__init__(f"Group {group_id!r} cannot go inside itself or one of its own subgroups")


def create_group(board: GroupBoard, new_group: NewGroup) -> PrGroup:
    if new_group.parent_id is not None:
        _find_group(board, new_group.parent_id)
    taken_ids = {group.id for group in board.groups}
    group = PrGroup(
        id=_new_group_id(new_group.name, taken_ids),
        name=new_group.name.strip(),
        parent_id=new_group.parent_id,
        area=new_group.area,
        jira_key=new_group.jira_key,
    )
    board.groups.append(group)
    return group


def update_group(board: GroupBoard, group_id: str, details: GroupDetails) -> PrGroup:
    group = _find_group(board, group_id)
    group.name = details.name.strip()
    group.jira_key = details.jira_key
    return group


def move_group_into(board: GroupBoard, group_id: str, move: MoveGroupInto) -> PrGroup:
    group = _find_group(board, group_id)
    if move.parent_id is not None:
        _find_group(board, move.parent_id)
        if _would_be_inside_itself(board, group_id, move.parent_id):
            raise GroupInsideItself(group_id)
    area_before_move = _area_of(board, group)
    board.groups.remove(group)
    group.parent_id = move.parent_id
    group.area = move.area or area_before_move
    board.groups.append(group)
    return group


def move_group_before(board: GroupBoard, group_id: str, move: MoveGroupBefore) -> PrGroup:
    group = _find_group(board, group_id)
    next_sibling = _find_group(board, move.before_id)
    if next_sibling.id == group.id:
        return group
    if next_sibling.parent_id is not None and _would_be_inside_itself(board, group_id, next_sibling.parent_id):
        raise GroupInsideItself(group_id)
    group.area = _area_of(board, next_sibling)
    board.groups.remove(group)
    board.groups.insert(board.groups.index(next_sibling), group)
    group.parent_id = next_sibling.parent_id
    return group


def delete_group(board: GroupBoard, group_id: str) -> None:
    group = _find_group(board, group_id)
    area = _area_of(board, group)
    subgroups = [subgroup for subgroup in board.groups if subgroup.parent_id == group_id]
    for subgroup in subgroups:
        subgroup.parent_id = group.parent_id
        subgroup.area = area
        board.groups.remove(subgroup)
    place_of_deleted_group = board.groups.index(group)
    board.groups[place_of_deleted_group : place_of_deleted_group + 1] = subgroups
    board.group_by_pr = {pr_id: placed_in for pr_id, placed_in in board.group_by_pr.items() if placed_in != group_id}


def place_pr(board: GroupBoard, pr_id: str, placement: PrPlacement) -> None:
    if placement.group_id is None:
        board.group_by_pr.pop(pr_id, None)
        return
    _find_group(board, placement.group_id)
    board.group_by_pr[pr_id] = placement.group_id


def prune_closed_prs_from_groups(board: GroupBoard, views: list[PrView]) -> None:
    open_pr_ids = {view.id for view in views}
    board.group_by_pr = {pr_id: group_id for pr_id, group_id in board.group_by_pr.items() if pr_id in open_pr_ids}


def group_tree(board: GroupBoard, views: list[PrView]) -> GroupTree:
    known_group_ids = {group.id for group in board.groups}
    unsorted: list[TreePr] = []
    prs_by_group: dict[str, list[TreePr]] = {}
    for view in views:
        group_id = board.group_by_pr.get(view.id)
        if group_id is None or group_id not in known_group_ids:
            unsorted.append(_tree_pr(view))
        else:
            prs_by_group.setdefault(group_id, []).append(_tree_pr(view))

    def node_of(group: PrGroup, area: GroupArea) -> GroupNode:
        subgroups = [node_of(subgroup, area) for subgroup in board.groups if subgroup.parent_id == group.id]
        return GroupNode(
            id=group.id,
            name=group.name,
            jira_key=group.jira_key,
            area=area,
            prs=prs_by_group.get(group.id, []),
            groups=subgroups,
        )

    top_level_groups = [group for group in board.groups if group.parent_id is None]
    return GroupTree(
        unsorted=unsorted,
        focus=[node_of(group, group.area) for group in top_level_groups if group.area == GroupArea.FOCUS],
        back_burner=[node_of(group, group.area) for group in top_level_groups if group.area == GroupArea.BACK_BURNER],
    )


def _tree_pr(view: PrView) -> TreePr:
    return TreePr(id=view.id, repo=view.repo, number=view.number, title=view.title, bucket=view.bucket, next_action=view.next_action)


def _find_group(board: GroupBoard, group_id: str) -> PrGroup:
    for group in board.groups:
        if group.id == group_id:
            return group
    raise UnknownGroup(group_id)


def _top_level_group_of(board: GroupBoard, group: PrGroup) -> PrGroup:
    while group.parent_id is not None:
        group = _find_group(board, group.parent_id)
    return group


def _area_of(board: GroupBoard, group: PrGroup) -> GroupArea:
    return _top_level_group_of(board, group).area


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
