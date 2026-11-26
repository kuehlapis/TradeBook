import portfolio_tracker as pt


def test_package_imports() -> None:
    assert pt is not None


def test_version() -> None:
    assert pt.__version__ == "0.1.0"
