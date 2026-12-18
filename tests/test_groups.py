import pytest
from builders import ME, NOW, pull_request

from pr_radar.analysis import PrView, analyze_my_pr
from pr_radar.groups import (
    GroupArea,
    GroupBoard,
    GroupDetails,
    GroupInsideItself,
    MoveGroupBefore,
    MoveGroupInto,
    NewGroup,
    PrGroup,
    PrPlacement,
    UnknownGroup,
    create_group,
    delete_group,
    group_tree,
    move_group_before,
    move_group_into,
    place_pr,
    prune_closed_prs_from_groups,
    update_group,
)


def view_of(pr_id: str, title: str = "Add login page") -> PrView:
    return analyze_my_pr(pull_request(pr_id=pr_id, title=title), ME, NOW, 7, [])


def board_with_language_epic() -> GroupBoard:
    return GroupBoard(
        groups=[
            PrGroup(id="language", name="Reply in the user's language", jira_key="PROJ-412"),
            PrGroup(id="backend", name="Backend", parent_id="language"),
            PrGroup(id="frontend", name="Frontend", parent_id="language"),
            PrGroup(id="tidy-ups", name="Tidy-ups", area=GroupArea.BACK_BURNER),
        ],
        group_by_pr={"PR_1": "backend", "PR_2": "tidy-ups"},
    )


def group_ids_in_order(board: GroupBoard) -> list[str]:
    return [group.id for group in board.groups]


class TestCreateGroup:
    def test_gives_the_group_a_readable_id_from_its_name(self):
        board = GroupBoard()
        group = create_group(board, NewGroup(name="Faster search"))
        assert group.id == "faster-search"

    def test_adds_a_number_when_the_readable_id_is_taken(self):
        board = GroupBoard()
        create_group(board, NewGroup(name="Docs"))
        group = create_group(board, NewGroup(name="docs!"))
        assert group.id == "docs-2"

    def test_puts_a_new_group_inside_its_parent(self):
        board = board_with_language_epic()
        group = create_group(board, NewGroup(name="Retries", parent_id="language"))
        assert group.parent_id == "language"

    def test_refuses_a_parent_that_does_not_exist(self):
        with pytest.raises(UnknownGroup):
            create_group(GroupBoard(), NewGroup(name="Retries", parent_id="missing"))


class TestUpdateGroup:
    def test_renames_a_group_and_clears_its_jira_key(self):
        board = board_with_language_epic()
        group = update_group(board, "language", GroupDetails(name="Language", jira_key=None))
        assert (group.name, group.jira_key) == ("Language", None)


class TestMoveGroupInto:
    def test_puts_a_group_inside_another_group(self):
        board = board_with_language_epic()
        move_group_into(board, "tidy-ups", MoveGroupInto(parent_id="language"))
        assert board.groups[-1] == PrGroup(id="tidy-ups", name="Tidy-ups", parent_id="language", area=GroupArea.BACK_BURNER)

    def test_parks_a_top_level_group_on_the_back_burner(self):
        board = board_with_language_epic()
        move_group_into(board, "language", MoveGroupInto(area=GroupArea.BACK_BURNER))
        assert [node.id for node in group_tree(board, []).back_burner] == ["tidy-ups", "language"]

    def test_a_subgroup_lifted_to_the_top_keeps_the_area_it_was_in(self):
        board = board_with_language_epic()
        move_group_into(board, "language", MoveGroupInto(area=GroupArea.BACK_BURNER))
        move_group_into(board, "backend", MoveGroupInto(parent_id=None))
        assert [node.id for node in group_tree(board, []).back_burner] == ["tidy-ups", "language", "backend"]

    def test_refuses_to_put_a_group_inside_its_own_subgroup(self):
        board = board_with_language_epic()
        with pytest.raises(GroupInsideItself):
            move_group_into(board, "language", MoveGroupInto(parent_id="backend"))

    def test_refuses_to_put_a_group_inside_itself(self):
        board = board_with_language_epic()
        with pytest.raises(GroupInsideItself):
            move_group_into(board, "language", MoveGroupInto(parent_id="language"))


class TestMoveGroupBefore:
    def test_puts_a_group_just_before_another_group(self):
        board = board_with_language_epic()
        move_group_before(board, "frontend", MoveGroupBefore(before_id="backend"))
        assert group_ids_in_order(board) == ["language", "frontend", "backend", "tidy-ups"]

    def test_takes_the_parent_and_area_of_the_group_it_goes_before(self):
        board = board_with_language_epic()
        move_group_before(board, "backend", MoveGroupBefore(before_id="tidy-ups"))
        assert [node.id for node in group_tree(board, []).back_burner] == ["backend", "tidy-ups"]

    def test_refuses_to_put_a_group_before_one_of_its_own_subgroups(self):
        board = board_with_language_epic()
        with pytest.raises(GroupInsideItself):
            move_group_before(board, "language", MoveGroupBefore(before_id="frontend"))


class TestDeleteGroup:
    def test_sends_the_prs_of_a_deleted_group_to_unsorted(self):
        board = board_with_language_epic()
        delete_group(board, "tidy-ups")
        assert board.group_by_pr == {"PR_1": "backend"}

    def test_moves_the_subgroups_of_a_deleted_group_up_one_level(self):
        board = board_with_language_epic()
        delete_group(board, "language")
        assert [node.id for node in group_tree(board, []).focus] == ["backend", "frontend"]

    def test_subgroups_of_a_parked_group_stay_on_the_back_burner_when_it_is_deleted(self):
        board = board_with_language_epic()
        move_group_into(board, "language", MoveGroupInto(area=GroupArea.BACK_BURNER))
        delete_group(board, "language")
        assert [node.id for node in group_tree(board, []).back_burner] == ["tidy-ups", "backend", "frontend"]

    def test_the_subgroups_of_a_deleted_group_take_its_place_in_the_list(self):
        board = board_with_language_epic()
        create_group(board, NewGroup(name="Docs"))
        move_group_before(board, "docs", MoveGroupBefore(before_id="language"))
        delete_group(board, "language")
        assert [node.id for node in group_tree(board, []).focus] == ["docs", "backend", "frontend"]


class TestPlacePr:
    def test_puts_a_pr_in_a_group(self):
        board = board_with_language_epic()
        place_pr(board, "PR_3", PrPlacement(group_id="frontend"))
        assert board.group_by_pr["PR_3"] == "frontend"

    def test_a_pr_moved_to_another_group_leaves_its_old_group(self):
        board = board_with_language_epic()
        place_pr(board, "PR_1", PrPlacement(group_id="frontend"))
        assert board.group_by_pr == {"PR_1": "frontend", "PR_2": "tidy-ups"}

    def test_sends_a_pr_back_to_unsorted(self):
        board = board_with_language_epic()
        place_pr(board, "PR_1", PrPlacement(group_id=None))
        assert board.group_by_pr == {"PR_2": "tidy-ups"}

    def test_refuses_a_group_that_does_not_exist(self):
        with pytest.raises(UnknownGroup):
            place_pr(GroupBoard(), "PR_1", PrPlacement(group_id="missing"))


class TestPruneClosedPrsFromGroups:
    def test_forgets_the_group_of_a_pr_that_is_no_longer_open(self):
        board = board_with_language_epic()
        prune_closed_prs_from_groups(board, [view_of("PR_1")])
        assert board.group_by_pr == {"PR_1": "backend"}


class TestGroupTree:
    def test_a_new_pr_is_unsorted(self):
        tree = group_tree(board_with_language_epic(), [view_of("PR_9")])
        assert [pr.id for pr in tree.unsorted] == ["PR_9"]

    def test_shows_a_pr_inside_its_subgroup(self):
        tree = group_tree(board_with_language_epic(), [view_of("PR_1")])
        assert [pr.id for pr in tree.focus[0].groups[0].prs] == ["PR_1"]

    def test_a_subgroup_is_in_the_area_of_its_top_level_group(self):
        board = board_with_language_epic()
        move_group_into(board, "language", MoveGroupInto(area=GroupArea.BACK_BURNER))
        tree = group_tree(board, [])
        assert tree.back_burner[1].groups[0].area == GroupArea.BACK_BURNER

    def test_splits_top_level_groups_into_focus_and_back_burner(self):
        tree = group_tree(board_with_language_epic(), [])
        assert ([node.id for node in tree.focus], [node.id for node in tree.back_burner]) == (["language"], ["tidy-ups"])
