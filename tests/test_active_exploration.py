from mock_hw.active_exploration_node import choose_frontier, find_frontiers


def test_frontier_detector_finds_boundary_between_free_and_unknown() -> None:
    # 5x5 map with a known free corridor next to unknown space.
    cells = [
        100,
        100,
        100,
        100,
        100,
        100,
        0,
        0,
        -1,
        100,
        100,
        0,
        0,
        -1,
        100,
        100,
        0,
        0,
        -1,
        100,
        100,
        100,
        100,
        100,
        100,
    ]

    frontiers = find_frontiers(
        cells,
        width=5,
        height=5,
        resolution_m=0.5,
        origin_x_m=-1.0,
        origin_y_m=-1.0,
        min_cells=2,
    )

    assert frontiers
    assert frontiers[0].cell_count >= 3
    assert frontiers[0].centroid_x_m > -0.2


def test_frontier_selector_prefers_near_large_cluster() -> None:
    frontiers = find_frontiers(
        [
            100,
            100,
            100,
            100,
            100,
            100,
            0,
            0,
            -1,
            100,
            100,
            100,
            100,
            100,
            100,
            100,
            -1,
            0,
            0,
            100,
            100,
            100,
            100,
            100,
            100,
        ],
        width=5,
        height=5,
        resolution_m=1.0,
        origin_x_m=0.0,
        origin_y_m=0.0,
        min_cells=1,
    )

    chosen = choose_frontier(frontiers, robot_x_m=1.0, robot_y_m=1.0)

    assert chosen is not None
    assert chosen.centroid_y_m < 2.0
