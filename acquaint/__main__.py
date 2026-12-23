# PYTHON_ARGCOMPLETE_OK
"""``acquaint`` on the command line: ``cw`` over :data:`acquaint.tools.TOOLS`, with ``sync_*`` as a ``sync`` group.

``--json`` anywhere prints the tool's result dict instead of text; ``-`` as the text
of ``check``, ``style-lint`` or ``remember`` reads it from stdin. The exit status is the
same either way (:func:`acquaint.render.exit_code`).

``acquaint --caller NAME VERB …`` (first, before the verb) or ``$ACQUAINT_CALLER`` answers as
that caller: three verbs, every answer filtered (:mod:`acquaint.callers`).
"""

import contextlib
import functools
import json
import sys
from pathlib import Path

import cw

from acquaint import callers, tools
from acquaint.render import exit_code, render


def _command(func):
    @functools.wraps(func)
    def command(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except (tools.AcquaintError, ValueError) as error:
            raise cw.CommandError(str(error)) from error

    return command


def _text(value):
    """A text argument: ``-`` reads it from stdin."""
    if value != "-":
        return value
    try:
        # a caller's text is short; no more than this is ever read from one
        return sys.stdin.read(None if callers.caller_name() is None else 10_000)
    except UnicodeDecodeError:
        raise tools.AcquaintError("the text on stdin is not valid UTF-8") from None


def _split_caller(argv):
    """``(caller, the other arguments)``. ``--caller`` counts only before the verb, where a gate writes it: after the verb it is that verb's own option, or an error."""
    if not argv or argv[0].partition("=")[0] != "--caller":
        return None, argv
    _, given, name = argv[0].partition("=")
    return (name, argv[1:]) if given else ("".join(argv[1:2]), argv[2:])


def _audience_json(value):
    """``--audience-json``: ``-`` reads stdin, text starting with ``{`` is the record itself, anything else is a file."""
    if value in (None, ""):
        return None
    if value == "-":
        return sys.stdin.read()
    if value.lstrip().startswith("{"):
        return value
    try:
        return Path(value).read_text(encoding="utf-8")
    except OSError as error:
        raise tools.AcquaintError(
            f"--audience-json {value}: {error.strerror or error}"
        ) from error


def _egress(as_json):
    def egress(result, *, out, err):
        if as_json:
            print(json.dumps(result, indent=2, ensure_ascii=False), file=out)
            return exit_code(result)
        stdout, stderr, code = render(result)
        print(stderr, file=err) if stderr else None
        print(stdout, file=out) if stdout else None
        return code

    return egress


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):  # a cp1252 pipe must not crash on "·" or "→"
        getattr(stream, "reconfigure", lambda **_: None)(errors="backslashreplace")
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    caller, args = _split_caller([a for a in argv if a != "--json"])
    try:
        with contextlib.nullcontext() if caller is None else callers.calling_as(caller):
            if callers.caller_name() is None:
                code = _dispatch(args, as_json)
            else:
                code = _dispatch_for_caller(args, as_json)
    except (
        tools.AcquaintError
    ) as error:  # raised while decoding an argument, before any tool runs
        print(f"acquaint: {error}", file=sys.stderr)
        code = 1
    raise SystemExit(code)


def _dispatch_for_caller(args, as_json):
    """In caller mode the command line itself has only the verbs and options a caller may use, so nothing else is even parsed; no message carries what went wrong inside."""
    callers.read_caller()  # a caller nobody listed gets no help page either
    offered = {f.__name__: _command(f) for f in callers.for_callers(tools.TOOLS)}
    if args and args[0] not in {*offered, "-h", "--help"}:
        raise callers.CallerError(
            f"refused: a caller may use only {', '.join(callers.CALLER_TOOLS)}"
        )
    try:
        return cw.dispatch(
            offered,
            args,
            prog="acquaint",
            convention=cw.MODERN,
            egress=_egress(as_json),
            config={"remember": {"text": {"codec": _text}}},
        )
    except tools.AcquaintError:
        raise
    except Exception:  # noqa: BLE001 - a traceback shows paths and lines of records
        raise callers.CallerError(callers.FAILED) from None


def _dispatch(args, as_json):
    commands = {
        f.__name__.replace("_", "-"): _command(f)
        for f in tools.TOOLS
        if not f.__name__.startswith("sync_")
    }
    commands["sync"] = {
        f.__name__.removeprefix("sync_"): _command(f)
        for f in tools.TOOLS
        if f.__name__.startswith("sync_")
    }
    stdin = {"text": {"codec": _text}}
    disclosure = {
        "projects": {
            "flags": ["--project"],
            "action": "extend",
            "nargs": "+",
            "dest": "projects",
        },
        "audience": {
            "flags": ["--audience-json"],
            "dest": "audience",
            "codec": _audience_json,
        },
    }
    brief = {"audience": disclosure["audience"]}
    config = {
        "check": stdin,
        "style-lint": stdin,
        "asks-from-inbound": stdin,
        "remember": stdin,
        "disclosure": disclosure,
        "brief": brief,
    }
    return cw.dispatch(
        commands,
        args,
        prog="acquaint",
        convention=cw.MODERN,
        egress=_egress(as_json),
        config=config,
    )


if __name__ == "__main__":
    main()
