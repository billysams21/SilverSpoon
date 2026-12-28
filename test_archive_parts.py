"""Run with python test_archive_parts.py, no GUI or downloads needed."""
from archive_parts import check_parts


def test_folders_and_formats_are_independent():
    reports = check_parts([("a", "Demo.part01.rar"), ("a", "Demo.part03.rar"),
                           ("b", "Demo.part02.rar"), ("a", "Demo.7z.001"),
                           ("a", "Demo.zip.003"), ("a", "Demo.rar.001")])
    assert [issues for _, issues in reports] == [
        ["Missing: Demo.part02.rar"], ["Missing: Demo.part01.rar"], [],
        ["Missing: Demo.zip.001 to Demo.zip.002"], []]


def test_duplicates_and_sorting():
    reports = check_parts([("a", f"book.PART{n}.RAR") for n in ("3", "02", "1", "2")])
    assert reports[0][1] == ["Repeated part number: 2 (2 entries)"]
    assert check_parts([("a", "demo.part0.rar")])[0][1] == ["Unexpected part zero: demo.part0.rar"]


def test_non_archives_and_large_gaps():
    assert check_parts([("a", f) for f in ("movie.2025", "file.rar", "file.7z", "x.part1.rar.txt")]) == []
    issues = check_parts([("a", "data.7z.001"), ("a", "data.7z.999999999")])[0][1]
    assert issues == ["Missing: data.7z.002 to data.7z.999999998"]


if __name__ == "__main__":
    for test in (test_folders_and_formats_are_independent, test_duplicates_and_sorting,
                 test_non_archives_and_large_gaps):
        test()
        print("ok", test.__name__)
