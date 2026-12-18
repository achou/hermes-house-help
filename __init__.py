"""House Help: book house help on Pronto and Snabbit through an Android phone on USB.

Wiring goes only through the public plugin API: `ctx.register_skill` (the agent's booking
procedure and screen maps), `ctx.register_cli_command` (`hermes house-help ...`), the plugin's
own settings (`ctx.get_config` / `ctx.set_config`) and `plugins.plugin_storage.plugin_data_dir`.
The code lives in `house_help/`; `hh.py` is the agent's fast path to the same commands.
"""
from __future__ import annotations

from pathlib import Path

from .house_help import cli as _cli

NAME = "house-help"
_SKILL = Path(__file__).resolve().parent / "skills" / "house-help" / "SKILL.md"


def register(ctx) -> None:
    """Plugin entry point, called by the Hermes plugin loader."""

    def handle(args) -> None:
        from plugins.plugin_storage import plugin_data_dir

        bridge = _cli.Bridge(get=lambda key: ctx.get_config(key, default=None),
                             put=lambda key, value: ctx.set_config(key, value),
                             data_dir=Path(plugin_data_dir(NAME)))
        bridge.refresh()
        code = _cli.dispatch(args, bridge)
        if code:
            raise SystemExit(code)

    ctx.register_skill(name=NAME, path=_SKILL,
                       description="Use when booking or checking house help on Pronto/Snabbit.")
    ctx.register_cli_command(name=NAME, help=_cli.HELP, description=_cli.HELP,
                             setup_fn=_cli.build, handler_fn=handle)


__all__ = ["register"]