import pytest

from smartdrop.naming import build_name, clean_stem, enforce_extension, readable, split_name


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a.pdf", ("a", ".pdf")),
        ("backup.tar.gz", ("backup", ".tar.gz")),
        ("2408.12345.pdf", ("2408.12345", ".pdf")),
        ("README", ("README", "")),
        (".gitignore", (".gitignore", "")),
    ],
)
def test_split_name(name, expected):
    assert split_name(name) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('a<b>:"/\\|?*c', "a b c"),
        ("../../etc/passwd", "etc passwd"),
        ("trailing. . ", "trailing"),
        ("CON", "_CON"),
        ("nul.backup", "_nul.backup"),
        ("invoice\u202efdp.exe", "invoicefdp.exe"),
        ("tab\tand\nline", "tab and line"),
        ("Résumé été", "Résumé été"),
        ("تقرير المشروع", "تقرير المشروع"),
        ("...", ""),
    ],
)
def test_clean_stem(raw, expected):
    assert clean_stem(raw) == expected


def test_long_names_are_cut():
    assert len(clean_stem("word " * 100)) <= 120


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        ("spaces", "2024-08-12 Quarterly Budget: Review".replace(":", "") + ".pdf"),
        ("snake", "2024-08-12_quarterly_budget_review.pdf"),
        ("kebab", "2024-08-12-quarterly-budget-review.pdf"),
    ],
)
def test_build_name_styles(style, expected):
    assert build_name("Quarterly Budget: Review", ".pdf", style=style, date="2024-08-12") == expected


def test_build_name_of_nothing_is_empty():
    assert build_name("???", ".pdf", style="snake") == ""


def test_extension_cannot_be_changed():
    assert enforce_extension("Report.pdf", "a.pdf") == "Report.pdf"
    assert enforce_extension("Report", "a.pdf") == "Report.pdf"
    assert enforce_extension("Report.exe", "a.pdf") == "Report.exe.pdf"
    with pytest.raises(ValueError):
        enforce_extension(" .pdf", "a.pdf")


def test_readable():
    assert readable("Q3_budget-final (2).xlsx") == "Q3 budget final"
