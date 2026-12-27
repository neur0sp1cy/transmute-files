"""TRANSMUTE Files - local-first file conversion.

Provides the backend contract, capability verification, dry-run planning
and (Milestone 1A) a safe job runner: ``BackendRegistry.prepare_job()`` +
``transmute_files.jobs.JobRunner``.
"""

__version__ = "0.6.0"

#: The JSON contract between the Omarchy plugin and this engine. The plugin
#: refuses an engine with a different number. Bump it whenever a change to the
#: CLI's ``--json`` output or arguments would break an older or newer plugin.
#: Plugin, engine and core versions move in lockstep (checked by the tests and
#: the distribution builder).
ENGINE_API = 1
