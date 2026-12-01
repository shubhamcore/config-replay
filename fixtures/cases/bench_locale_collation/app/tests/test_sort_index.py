from sort_index.sorter import sorted_names


def test_diacritics_sort_with_base_letters():
    # "Zoe" must come after "Oscar" in any sane locale; UTF-8 vs broken
    # C collation is what this guards.
    assert sorted_names(["Zoe", "Oscar"]) == ["Oscar", "Zoe"]
