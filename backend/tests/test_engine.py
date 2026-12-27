import pytest

from smartdrop import ai
from smartdrop import engine as engine_module
from smartdrop.embed import LexicalBackend
from smartdrop.engine import ApplyItem


def download(world, name, text):
    path = world / "Downloads" / name
    path.write_text(text, "utf-8")
    return path


@pytest.fixture
def fake_ai(monkeypatch):
    """Replace OpenAI. The test sets .answer to a function of the request."""

    class Fake:
        calls: list[dict] = []
        answer = None

    Fake.calls = []

    def suggest(settings, api_key, **request):
        Fake.calls.append(request)
        return Fake.answer(request)

    monkeypatch.setattr(engine_module, "get_api_key", lambda: "sk-test")
    monkeypatch.setattr(engine_module.ai, "suggest", suggest)
    return Fake


def suggestion(folder_ids, title="Agent Planning Survey", confidence="high"):
    return ai.Suggestion(
        title=title, date="2024-08-12", category="Research paper", summary="A survey.",
        folder_ids=folder_ids, confidence=confidence,
    )  # fmt: skip


def test_local_suggestion(engine, world):
    path = download(world, "scan001.txt", "Acme invoice for March\nTotal due: 40 EUR")
    result = engine.analyze(path)
    assert result.engine == "local" and result.warning is None
    assert result.suggested_name == "Acme invoice for March.txt"
    assert result.destinations[0].label == "Documents/Finance/Invoices"
    assert result.destinations[-1].path == str(world / "Downloads")


def test_matches_a_folder_by_name_alone(engine, world):
    (world / "Documents/Finance/Invoices/Invoice Acme March.txt").unlink()
    result = engine.analyze(download(world, "scan1.txt", "Acme invoice for March\nTotal due 40 EUR"))
    assert result.destinations[0].label == "Documents/Finance/Invoices"


def test_ai_suggestion_orders_folders(engine, world, fake_ai):
    fake_ai.answer = lambda r: suggestion([r["folders"].index("Documents/AI/Agents")])
    result = engine.analyze(download(world, "2408.12345.txt", "agents that plan"), "arxiv.org")
    assert result.suggested_name == "Agent Planning Survey.txt"
    assert result.destinations[0].label == "Documents/AI/Agents"
    assert fake_ai.calls[0]["file"]["downloaded_from"] == "arxiv.org"
    assert all(str(world) not in label for label in fake_ai.calls[0]["folders"])


def test_no_fitting_folder_keeps_the_file_in_place(engine, world, fake_ai):
    fake_ai.answer = lambda r: suggestion([])
    result = engine.analyze(download(world, "x.txt", "something"))
    assert result.destinations[0].path == str(world / "Downloads")


def test_ai_failure_falls_back_and_says_so(engine, world, fake_ai):
    def fail(_request):
        raise ai.AIError("OpenAI could not be reached.")

    fake_ai.answer = fail
    path = download(world, "x.txt", "Acme invoice for March")
    result = engine.analyze(path)
    assert result.engine == "local" and "could not be reached" in result.warning
    fake_ai.answer = lambda r: suggestion([0])
    assert engine.analyze(path).engine == "openai"


def test_repeated_analysis_is_reused_until_the_file_changes(engine, world, fake_ai):
    fake_ai.answer = lambda r: suggestion([0])
    path = download(world, "x.txt", "one")
    assert engine.analyze(path).id == engine.analyze(path).id and len(fake_ai.calls) == 1
    path.write_text("different content")
    engine.analyze(path)
    assert len(fake_ai.calls) == 2


def test_learns_folders_and_name_corrections_and_undo_forgets(engine, world, fake_ai):
    fake_ai.answer = lambda r: suggestion([])
    recipes = str(world / "Documents/Recipes")
    first = engine.analyze(download(world, "a.txt", "widget figures"))
    [applied] = engine.apply(
        [ApplyItem(path=first.path, new_name="Survey - Agents", destination=recipes, analysis_id=first.id)],
        "desktop",
    )
    assert applied.ok and applied.new_path.endswith("Survey - Agents.txt")

    second = engine.analyze(download(world, "b.txt", "more widget figures"))
    learned = second.destinations[0]
    assert learned.path == recipes
    assert learned.reason == "You chose this for similar files"
    assert fake_ai.calls[-1]["corrections"] == [
        {"suggested": "Agent Planning Survey.txt", "chosen": "Survey - Agents.txt"}
    ]

    engine.undo(applied.op_id)
    engine.analyze(download(world, "c.txt", "widget figures once more"))
    assert fake_ai.calls[-1]["corrections"] == []


def test_one_past_choice_is_offered_but_does_not_beat_an_exact_match(engine, world, fake_ai):
    fake_ai.answer = lambda r: suggestion([])
    recipes = str(world / "Documents/Recipes")
    first = engine.analyze(download(world, "a.txt", "agents"))
    engine.apply(
        [ApplyItem(path=first.path, new_name="n", destination=recipes, analysis_id=first.id)],
        "desktop",
    )
    offered = [d.path for d in engine.analyze(download(world, "b.txt", "agents again")).destinations]
    assert offered[0] == str(world / "Documents/AI/Agents") and recipes in offered


def test_extension_is_limited_to_offered_folders(engine, world):
    result = engine.analyze(download(world, "x.txt", "Acme invoice for March"))
    outside = world / "elsewhere"
    outside.mkdir()
    secret = world / "Documents/University/thesis.txt"
    secret.write_text("mine")
    offered = result.destinations[0].path

    def attempt(path, destination, analysis_id):
        item = ApplyItem(path=str(path), new_name="n", destination=str(destination), analysis_id=analysis_id)
        return engine.apply([item], "extension")[0]

    assert not attempt(result.path, outside, result.id).ok
    assert not attempt(secret, offered, result.id).ok
    assert not attempt(result.path, offered, None).ok
    assert secret.exists()
    assert attempt(result.path, offered, result.id).ok


def test_extension_cannot_undo_desktop_changes(engine, world):
    path = download(world, "x.txt", "x")
    item = ApplyItem(path=str(path), new_name="y", destination=str(world / "Documents"))
    [applied] = engine.apply([item], "desktop")
    with pytest.raises(engine_module.MoveError, match="its own"):
        engine.undo(applied.op_id, "extension")


def test_batch_undo_and_partial_failure(engine, world):
    paths = [download(world, f"{n}.txt", n) for n in "abc"]
    items = [ApplyItem(path=str(p), new_name="same", destination=str(world / "Documents")) for p in paths]
    items.append(ApplyItem(path=str(world / "gone.txt"), new_name="z", destination=str(world)))
    results = engine.apply(items, "desktop")
    assert [r.ok for r in results] == [True, True, True, False]
    assert len({r.new_path for r in results[:3]}) == 3
    undone = engine.undo_batch(engine.history()[0].batch)
    assert all(r.ok for r in undone) and all(p.read_text() == p.stem for p in paths)


def test_duplicates_are_rechecked_before_moving(engine, world):
    a, b, c = (download(world, name, "same") for name in ("a.txt", "b.txt", "c.txt"))
    groups, _ = engine.duplicates(world / "Downloads")
    assert len(groups) == 1 and len(groups[0]) == 3
    c.write_text("edited since the scan")
    results = engine.set_aside(world / "Downloads", a, [a, b, c], "batch")
    assert [r.ok for r in results] == [False, True, False]
    assert a.exists() and c.exists() and not b.exists()
    assert engine.duplicates(world / "Downloads")[0] == []
    engine.undo_batch("batch")
    assert b.read_text() == "same"


def test_lexical_matching_ignores_case_and_accents():
    vectors = LexicalBackend().encode(["Université Résumés", "universite resumes", "Kitchen"])
    assert vectors[0] @ vectors[1] > 0.99 > 0.3 > vectors[0] @ vectors[2]
