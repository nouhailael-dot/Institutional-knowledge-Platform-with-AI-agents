"""Explore and Map and Ask read the UM6P / OCP background (18 Dec 2026), from the
backend's one file, with no change to what they return."""
from src import um6p_profile


def test_the_platform_reads_the_backends_background():
    text = um6p_profile.context_text("answer")
    assert text.startswith("Background: the UM6P / OCP ecosystem")
    assert "Green Energy Park" in text and "never evidence" in text


def test_each_explore_and_map_stage_gets_its_tasks_line_and_the_word_for_word_search_none():
    planned = um6p_profile.for_stage("plan rules", "Planning")
    assert planned.endswith("plan rules") and "For searches:" in planned
    assert "For judging:" in um6p_profile.for_stage("s", "Selection")
    assert "For reading:" in um6p_profile.for_stage("s", "Organization research")
    assert um6p_profile.for_stage("exact", "Website search") == "exact"


def test_ask_and_its_sql_path_read_questions_with_the_background():
    from src import generate, router

    assert "For answering:" in generate._with_background(generate._system())
    assert "For answering:" in router._with_background("sql rules")
