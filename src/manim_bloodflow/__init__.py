"""CPU renderer for Manim's snapshot API."""

try:
    from .renderer import Blood, BloodRenderer
except ModuleNotFoundError as error:
    if error.name == "manim" or error.name.startswith(
        ("manim.renderer", "manim.appearance")
    ):
        raise ImportError(
            "Bloodflow requires Manim's snapshot API, not PyPI Manim 0.22.1. "
            "Install the 'host' extra for a tested upstream version."
        ) from error
    raise

__all__ = ["Blood", "BloodRenderer"]
