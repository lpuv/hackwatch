import pytest

from hackwatch.versions import compare_versions


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("1.1.0.5", "1.1.0.10", -1),
        ("v4.1.1", "4.1.1", 0),
        ("2.1.1.1", "2.1.1", 1),
        ("1.2.0", "1.2.0", 0),
    ],
)
def test_compare_versions(a, b, expected):
    assert compare_versions(a, b) == expected
