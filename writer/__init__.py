"""The one writer for the new database (schema ``directory``), decided 7 Dec 2026.

Pages, agents and jobs call it; none writes ``record``, ``organization``, ``event``,
``person``, ``relationship``, ``record_source`` or ``decision`` directly (AGENTS.md
rule 1). Each change is one transaction with who made it named: a person's account
(``Who.person``) or an agent by name (``Who.named_agent``).

Today: the Ecosystem Directory's buttons (``writer.directory``), Explore and Map's Save
(``writer.save``) and Review Results' decisions (``writer.review``). Data Feed and the
agents come next.
"""
from ._core import NotAllowed, NotFound, Who, WriterError, change, washington_dc
from . import agent, directory, review, save

__all__ = ["Who", "WriterError", "NotFound", "NotAllowed", "change", "washington_dc", "agent", "directory", "review", "save"]
