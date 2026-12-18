import pytest
from builders import ME, NOW, pull_request
from pydantic import ValidationError

from pr_radar.analysis import PrView, analyze_my_pr
from pr_radar.groups import (
    GroupArea,
    GroupBoard,
    GroupDetails,
    GroupInsideItself,
    MoveBefore,
    MoveInto,
    NewGroup,
    PlacedPr,
    PrGroup,
    PrNotPlaced,
    UnknownGroup,
    create_group,
    delete_group,
    group_tree,
    move_group_before,
    move_group_into,
    move_pr_before,
    move_pr_into,
    prune_closed_prs_from_groups,
    unplace_pr,
    update_group,
)


def view_of(pr_id: str) -> PrView:
    return analyze_my_pr(pull_request(pr_id=pr_id), ME, NOW, 7, [])


def board_with_language_epic() -> GroupBoard:
    return GroupBoard(
        entries=[
            PrGroup(id="language", name="Reply in the user's language", jira_key="PROJ-412"),
            PrGroup(id="backend", name="Backend", parent_id="language"),
            PrGroup(id="frontend", name="Frontend", parent_id="language"),
            PrGroup(id="tidy-ups", name="Tidy-ups", area=GroupArea.BACK_BURNER),
            PlacedPr(pr_id="PR_1", parent_id="backend"),
            PlacedPr(pr_id="PR_2", parent_id="tidy-ups"),
            PlacedPr(pr_id="PR_3"),
        ],
    )


def lane_ids(lane: list) -> list[str]:
    return [item.id for item in lane]


def placed_pr_ids_by_group(board: GroupBoard) -> dict[str, str | None]:
    return {entry.pr_id: entry.parent_id for entry in board.entries if isinstance(entry, PlacedPr)}


class TestGroupBoardLoading:
    def test_reads_the_first_saved_format_of_groups(self):
        first_format = {
            "groups": [{"id": "language", "name": "Language", "parent_id": None, "area": "focus", "jira_key": None}],
            "group_by_pr": {"PR_1": "language"},
        }
        board = GroupBoard.model_validate(first_format)
        assert board.entries == [PrGroup(id="language", name="Language"), PlacedPr(pr_id="PR_1", parent_id="language")]

    def test_reads_back_what_it_saved(self):
        board = board_with_language_epic()
        assert GroupBoard.model_validate_json(board.model_dump_json()) == board


class TestCreateGroup:
    def test_gives_the_group_a_readable_id_from_its_name(self):
        group = create_group(GroupBoard(), NewGroup(name="Faster search"))
        assert group.id == "faster-search"

    def test_adds_a_number_when_the_readable_id_is_taken(self):
        board = GroupBoard()
        create_group(board, NewGroup(name="Docs"))
        group = create_group(board, NewGroup(name="docs!"))
        assert group.id == "docs-2"

    def test_puts_a_new_group_inside_its_parent(self):
        group = create_group(board_with_language_epic(), NewGroup(name="Retries", parent_id="language"))
        assert group.parent_id == "language"

    def test_refuses_a_parent_that_does_not_exist(self):
        with pytest.raises(UnknownGroup):
            create_group(GroupBoard(), NewGroup(name="Retries", parent_id="missing"))


class TestUpdateGroup:
    def test_renames_a_group_and_clears_its_jira_key(self):
        group = update_group(board_with_language_epic(), "language", GroupDetails(name="Language", jira_key=None))
        assert (group.name, group.jira_key) == ("Language", None)


class TestMoveGroupInto:
    def test_puts_a_group_inside_another_group(self):
        board = board_with_language_epic()
        move_group_into(board, "tidy-ups", MoveInto(parent_id="language"))
        assert lane_ids(group_tree(board, []).focus[0].groups) == ["backend", "frontend", "tidy-ups"]

    def test_parks_a_top_level_group_on_the_back_burner(self):
        board = board_with_language_epic()
        move_group_into(board, "language", MoveInto(area=GroupArea.BACK_BURNER))
        assert lane_ids(group_tree(board, []).back_burner) == ["tidy-ups", "language"]

    def test_a_subgroup_lifted_to_the_top_keeps_the_area_it_was_in(self):
        board = board_with_language_epic()
        move_group_into(board, "language", MoveInto(area=GroupArea.BACK_BURNER))
        move_group_into(board, "backend", MoveInto(parent_id=None))
        assert lane_ids(group_tree(board, []).back_burner) == ["tidy-ups", "language", "backend"]

    def test_refuses_to_put_a_group_inside_its_own_subgroup(self):
        with pytest.raises(GroupInsideItself):
            move_group_into(board_with_language_epic(), "language", MoveInto(parent_id="backend"))

    def test_refuses_to_put_a_group_inside_itself(self):
        with pytest.raises(GroupInsideItself):
            move_group_into(board_with_language_epic(), "language", MoveInto(parent_id="language"))


class TestMoveGroupBefore:
    def test_puts_a_group_just_before_another_group(self):
        board = board_with_language_epic()
        move_group_before(board, "frontend", MoveBefore(before_group_id="backend"))
        assert lane_ids(group_tree(board, []).focus[0].groups) == ["frontend", "backend"]

    def test_takes_the_parent_and_area_of_the_group_it_goes_before(self):
        board = board_with_language_epic()
        move_group_before(board, "backend", MoveBefore(before_group_id="tidy-ups"))
        assert lane_ids(group_tree(board, []).back_burner) == ["backend", "tidy-ups"]

    def test_puts_a_group_just_before_a_pr_that_is_in_no_group(self):
        board = board_with_language_epic()
        move_group_before(board, "tidy-ups", MoveBefore(before_pr_id="PR_3"))
        assert lane_ids(group_tree(board, [view_of("PR_3")]).focus) == ["language", "tidy-ups", "PR_3"]

    def test_refuses_to_put_a_group_before_one_of_its_own_subgroups(self):
        with pytest.raises(GroupInsideItself):
            move_group_before(board_with_language_epic(), "language", MoveBefore(before_group_id="frontend"))

    def test_refuses_a_move_that_names_two_places(self):
        with pytest.raises(ValidationError):
            MoveBefore(before_group_id="backend", before_pr_id="PR_3")


class TestDeleteGroup:
    def test_sends_the_prs_of_a_deleted_group_to_unsorted(self):
        board = board_with_language_epic()
        delete_group(board, "tidy-ups")
        assert placed_pr_ids_by_group(board) == {"PR_1": "backend", "PR_3": None}

    def test_moves_the_subgroups_of_a_deleted_group_up_one_level(self):
        board = board_with_language_epic()
        delete_group(board, "language")
        assert lane_ids(group_tree(board, []).focus) == ["backend", "frontend"]

    def test_subgroups_of_a_parked_group_stay_on_the_back_burner_when_it_is_deleted(self):
        board = board_with_language_epic()
        move_group_into(board, "language", MoveInto(area=GroupArea.BACK_BURNER))
        delete_group(board, "language")
        assert lane_ids(group_tree(board, []).back_burner) == ["tidy-ups", "backend", "frontend"]

    def test_the_subgroups_of_a_deleted_group_take_its_place_in_the_list(self):
        board = board_with_language_epic()
        create_group(board, NewGroup(name="Docs"))
        move_group_before(board, "docs", MoveBefore(before_group_id="language"))
        delete_group(board, "language")
        assert lane_ids(group_tree(board, []).focus) == ["docs", "backend", "frontend"]


class TestMovePrInto:
    def test_puts_an_unsorted_pr_in_a_group(self):
        board = board_with_language_epic()
        move_pr_into(board, "PR_9", MoveInto(parent_id="frontend"))
        assert placed_pr_ids_by_group(board)["PR_9"] == "frontend"

    def test_a_pr_moved_to_another_group_leaves_its_old_group(self):
        board = board_with_language_epic()
        move_pr_into(board, "PR_1", MoveInto(parent_id="frontend"))
        assert placed_pr_ids_by_group(board) == {"PR_2": "tidy-ups", "PR_3": None, "PR_1": "frontend"}

    def test_puts_an_unsorted_pr_on_its_own_at_the_end_of_focus(self):
        board = board_with_language_epic()
        move_pr_into(board, "PR_9", MoveInto())
        assert lane_ids(group_tree(board, [view_of("PR_3"), view_of("PR_9")]).focus) == ["language", "PR_3", "PR_9"]

    def test_parks_a_pr_that_is_in_no_group(self):
        board = board_with_language_epic()
        move_pr_into(board, "PR_3", MoveInto(area=GroupArea.BACK_BURNER))
        assert lane_ids(group_tree(board, [view_of("PR_3")]).back_burner) == ["tidy-ups", "PR_3"]

    def test_a_pr_taken_out_of_a_group_stays_in_the_area_of_that_group(self):
        board = board_with_language_epic()
        move_pr_into(board, "PR_2", MoveInto(parent_id=None))
        assert lane_ids(group_tree(board, [view_of("PR_2")]).back_burner) == ["tidy-ups", "PR_2"]

    def test_refuses_a_group_that_does_not_exist(self):
        with pytest.raises(UnknownGroup):
            move_pr_into(GroupBoard(), "PR_1", MoveInto(parent_id="missing"))


class TestMovePrBefore:
    def test_puts_a_pr_on_its_own_just_before_a_group(self):
        board = board_with_language_epic()
        move_pr_before(board, "PR_3", MoveBefore(before_group_id="language"))
        assert lane_ids(group_tree(board, [view_of("PR_3")]).focus) == ["PR_3", "language"]

    def test_takes_the_area_of_what_it_goes_before(self):
        board = board_with_language_epic()
        move_pr_before(board, "PR_9", MoveBefore(before_group_id="tidy-ups"))
        assert lane_ids(group_tree(board, [view_of("PR_9")]).back_burner) == ["PR_9", "tidy-ups"]

    def test_puts_a_pr_before_another_pr_that_is_in_no_group(self):
        board = board_with_language_epic()
        move_pr_before(board, "PR_9", MoveBefore(before_pr_id="PR_3"))
        assert lane_ids(group_tree(board, [view_of("PR_3"), view_of("PR_9")]).focus) == ["language", "PR_9", "PR_3"]

    def test_refuses_to_go_before_an_unsorted_pr(self):
        with pytest.raises(PrNotPlaced):
            move_pr_before(board_with_language_epic(), "PR_3", MoveBefore(before_pr_id="PR_9"))


class TestUnplacePr:
    def test_sends_a_pr_back_to_unsorted(self):
        board = board_with_language_epic()
        unplace_pr(board, "PR_1")
        assert [pr.id for pr in group_tree(board, [view_of("PR_1")]).unsorted] == ["PR_1"]


class TestPruneClosedPrsFromGroups:
    def test_forgets_the_place_of_a_pr_that_is_no_longer_open(self):
        board = board_with_language_epic()
        prune_closed_prs_from_groups(board, [view_of("PR_1")])
        assert placed_pr_ids_by_group(board) == {"PR_1": "backend"}


class TestGroupTree:
    def test_a_new_pr_is_unsorted(self):
        tree = group_tree(board_with_language_epic(), [view_of("PR_9")])
        assert lane_ids(tree.unsorted) == ["PR_9"]

    def test_shows_a_pr_inside_its_subgroup(self):
        tree = group_tree(board_with_language_epic(), [view_of("PR_1")])
        assert lane_ids(tree.focus[0].groups[0].prs) == ["PR_1"]

    def test_a_subgroup_is_in_the_area_of_its_top_level_group(self):
        board = board_with_language_epic()
        move_group_into(board, "language", MoveInto(area=GroupArea.BACK_BURNER))
        tree = group_tree(board, [])
        assert tree.back_burner[1].groups[0].area == GroupArea.BACK_BURNER

    def test_shows_groups_and_prs_in_no_group_in_one_ordered_lane(self):
        tree = group_tree(board_with_language_epic(), [view_of("PR_3")])
        assert [(item.kind, item.id) for item in tree.focus] == [("group", "language"), ("pr", "PR_3")]

    def test_leaves_out_a_placed_pr_that_is_no_longer_open(self):
        tree = group_tree(board_with_language_epic(), [])
        assert lane_ids(tree.focus) == ["language"]

    def test_an_empty_board_puts_every_pr_in_unsorted(self):
        tree = group_tree(GroupBoard(), [view_of("PR_1")])
        assert (lane_ids(tree.unsorted), tree.focus, tree.back_burner) == (["PR_1"], [], [])
