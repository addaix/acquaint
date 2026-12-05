"""Consumer-driven contract test: what acquaint relies on from ``correspond`` (``acquaint->correspond``).

``acquaint.pack.read_correspond`` is the default ``conversation_reader``. It calls
``correspond_tools.read(ref, since=, limit=)`` and ``correspond.parse_ref(ref)``, and reads
``.kind`` and ``.parent.encoded`` off the parsed reference. Skipped when ``correspond`` is
not installed; where it is, drift in those names fails here, in the consumer's suite.
"""

import inspect

import pytest

correspond = pytest.importorskip("correspond")
correspond_tools = pytest.importorskip("correspond.tools")


def test_tools_read_signature():
    params = inspect.signature(correspond_tools.read).parameters
    assert next(iter(params)) == "ref"
    for name in ("since", "limit"):
        assert params[name].kind is inspect.Parameter.KEYWORD_ONLY
        assert params[name].default is None


def test_parse_ref_takes_a_ref():
    params = inspect.signature(correspond.parse_ref).parameters
    assert next(iter(params)) == "ref"


def test_parsed_reference_has_the_fields_the_pack_reads():
    try:
        parsed = correspond.parse_ref("whatsapp:ada-lovelace")
    except ModuleNotFoundError as error:  # a registry dependency of correspond is absent
        pytest.skip(f"correspond's channel registry is not importable: {error}")
    assert hasattr(parsed, "kind")
    assert hasattr(parsed, "parent")
    if parsed.parent is not None:
        assert isinstance(parsed.parent.encoded, str)

