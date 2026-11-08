from media_namer.naming import MAX_SLUG, date_slug, reserved_on_windows, safe_stem, slugify, unique_name


def test_slugify():
    assert slugify("Red Bicycle, Brick Wall!") == "red-bicycle-brick-wall"
    assert slugify('"golden_retriever   puppy"') == "golden-retriever-puppy"
    assert slugify("--a--b--") == "a-b"
    assert slugify("Café ☕ au lait") == "caf-au-lait"
    assert slugify("") == ""


def test_long_slugs_are_cut_at_a_word_boundary():
    s = slugify(" ".join(["word"] * 40))
    assert len(s) <= MAX_SLUG and not s.endswith("-") and s.startswith("word-word")


def test_reserved_windows_names_get_a_suffix():
    for name in ("con", "NUL", "com1", "lpt9", "aux."):
        assert reserved_on_windows(name)
        assert not reserved_on_windows(safe_stem(name.rstrip(".")))
    assert not reserved_on_windows("console")
    assert safe_stem("") == "unnamed"


def test_unique_name_ignores_letter_case():
    taken = {"cat.jpg", "cat_2.jpg"}
    assert unique_name("cat", ".jpg", taken) == "cat_3.jpg"
    assert unique_name("Cat", ".jpg", {"cat.jpg"}) == "Cat_2.jpg"
    assert unique_name("dog", ".jpg", taken) == "dog.jpg"


def test_date_slug():
    from datetime import datetime
    assert date_slug(datetime(2024, 6, 1, 9, 5, 7)) == "2024-06-01_09-05-07"
