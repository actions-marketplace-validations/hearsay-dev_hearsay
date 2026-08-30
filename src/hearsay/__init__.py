"""hearsay — deterministic fact-checking for AI-agent PR descriptions.

PR descriptions written by coding agents are self-reported and
systematically overconfident. hearsay extracts checkable claims from a
description and verifies each one against the actual diff with plain
static analysis: regex, git plumbing and the stdlib `ast` module.
No LLM, no API keys, no network.
"""

__version__ = "0.6.0"
