from importlib.metadata import distribution

import pytest

from manim_bloodflow import Blood


def test_installed_renderer_entry_point():
    entries = distribution("manim-bloodflow").entry_points
    (provider,) = entries.select(group="manim.renderers", name="bloodflow")
    configure = provider.load()
    assert configure({}) == Blood()
    options = {
        "bloom": "0.25",
        "threshold": "2.5",
        "levels": "3",
        "reinhard": "TRUE",
        "samples": "04",
        "parallel": "True",
        "shared_edges": "true",
    }
    factory = configure(options)
    expected = Blood(
        bloom=0.25,
        threshold=2.5,
        levels=3,
        reinhard=True,
        samples=4,
        parallel=True,
        shared_edges=True,
    )
    assert factory == expected
    assert factory.cache_identity == expected.cache_identity
    assert configure({"reinhard": "false"}) == Blood()


@pytest.mark.parametrize(
    "key,value",
    [
        ("paralell", "true"),
        ("parallel", "falsee"),
        ("reinhard", "yes"),
        ("bloom", "bright"),
        ("bloom", "nan"),
        ("threshold", "-1"),
        ("samples", "2"),
        ("samples", "4.0"),
        ("levels", "13"),
    ],
)
def test_invalid_config_reports_the_option(key, value):
    with pytest.raises(ValueError, match=key):
        Blood.from_config({key: value})


def test_config_requires_strings():
    with pytest.raises(TypeError, match="samples"):
        Blood.from_config({"samples": True})


def test_factory_rejects_string_boolean():
    with pytest.raises(TypeError, match="reinhard"):
        Blood(reinhard="false")


@pytest.mark.parametrize("key", ["bloom", "threshold", "samples", "levels"])
def test_factory_rejects_bool_as_number(key):
    with pytest.raises(ValueError, match=key):
        Blood(**{key: True})
