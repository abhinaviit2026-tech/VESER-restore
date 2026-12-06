"""Connector plugins. Each subpackage with a ``manifest.py`` is auto-discovered.

To add a new integration, drop a folder in here containing ``manifest.py``
(exporting ``MANIFEST``) and ``connector.py`` (the implementation). No core file
needs to change — the :class:`~vesper_os.core.manager.MCPManager` finds it.
"""
