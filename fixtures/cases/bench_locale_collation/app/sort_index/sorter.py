"""Sort display names for the index page using the process locale."""
import locale
import os


def make_collator():
    print(f"[sort-index] LC_ALL={os.environ.get('LC_ALL', '')} requested")
    locale.setlocale(locale.LC_ALL, "")
    return locale.strxfrm


def sorted_names(names: list[str]) -> list[str]:
    collate = make_collator()
    return sorted(names, key=collate)
