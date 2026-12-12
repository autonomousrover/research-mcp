"""Explicit commands; only export writes a catalog, never research sources."""
import argparse
import json
import math
from pathlib import Path
import sys
from . import __version__
from .catalog import build_catalog, write_catalog, load_catalog, check_sources, parse
from .search import search, fetch
from .runtime import SnapshotContext


def bindings(values):
    result = {}
    for value in values:
        alias, separator, path = value.partition('=')
        if not separator or not alias or not path or alias in result:
            raise ValueError('Use unique --repo alias=/absolute/checkout mappings')
        result[alias] = Path(path).resolve()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description='Research MCP: one JSON snapshot over existing research repositories.')
    parser.add_argument('--version', action='version', version=__version__)
    commands = parser.add_subparsers(dest='command', required=True)
    build = commands.add_parser('build', help='Export committed source evidence to one JSON file')
    build.add_argument('--project', required=True, type=Path)
    build.add_argument('--repo', action='append', default=[], metavar='ALIAS=PATH')
    build.add_argument('--output', required=True, type=Path)
    diagnose = commands.add_parser('diagnostics', help='Read-only process, connection and snapshot inventory')
    diagnose.add_argument('--footprint', action='store_true', help='Include macOS physical footprint (including compressed memory)')
    cleanup = commands.add_parser('cleanup', help='Remove dead receipts or stop a verified disconnected instance')
    cleanup.add_argument('--pid', type=int)
    cleanup.add_argument('--expect-start')
    configure = commands.add_parser('configure-codex', help='Preview or apply backed-up project-scoped registration')
    configure.add_argument('--project', type=Path, required=True, action='append')
    configure.add_argument('--executable', type=Path, required=True)
    configure.add_argument('--catalog', type=Path, required=True)
    configure.add_argument('--user-config', type=Path, default=Path.home() / '.codex/config.toml')
    configure.add_argument('--apply', action='store_true')
    for name in ('validate', 'check', 'search', 'fetch', 'serve'):
        p = commands.add_parser(name)
        p.add_argument('catalog', type=Path)
        if name == 'check':
            p.add_argument('--repo', action='append', default=[], metavar='ALIAS=PATH')
        if name == 'search':
            p.add_argument('query')
            p.add_argument('--evidence-kind', default='')
            p.add_argument('--status', default='')
            p.add_argument('--limit', type=int, default=10)
        if name == 'fetch':
            p.add_argument('id')
        if name == 'serve':
            p.add_argument('--eager', action='store_true', help='Validate/load before initialization instead of first research call')
            p.add_argument('--idle-unload-seconds', type=float, default=300,
                           help='Release parsed data after idle seconds (default 300; 0 disables eviction)')
            p.add_argument('--transport', choices=['stdio', 'streamable-http'], default='stdio')
            p.add_argument('--host', default='127.0.0.1')
            p.add_argument('--port', type=int, default=8000)
    args = parser.parse_args(argv)
    try:
        if args.command == 'configure-codex':
            from .configuration import configure
            result = configure(args.project, args.executable, args.catalog, args.user_config, args.apply)
        elif args.command == 'diagnostics':
            from .diagnostics import inventory
            result = inventory(args.footprint)
        elif args.command == 'cleanup':
            from .diagnostics import cleanup
            result = cleanup(args.pid, args.expect_start)
        elif args.command == 'build':
            repos = bindings(args.repo)
            target = args.output.resolve()
            if any(target.is_relative_to(root) for root in repos.values()):
                raise ValueError('Catalog output must be outside source repositories')
            value = build_catalog(parse(args.project.read_bytes()), repos)
            write_catalog(value, args.output)
            result = dict(output=str(args.output), records=len(value['records']),
                          documents=len(value['documents']), external=len(value['external']),
                          payload_sha256=value['payload_sha256'], bytes=args.output.stat().st_size)
        elif args.command == 'serve':
            from .server import create_server
            if not math.isfinite(args.idle_unload_seconds) or args.idle_unload_seconds < 0:
                raise ValueError('Idle unload seconds must be finite and nonnegative')
            with SnapshotContext(args.catalog, args.transport) as snapshot:
                server = create_server(args.catalog, eager=args.eager, snapshot=snapshot,
                                       idle_unload_seconds=args.idle_unload_seconds)
                options = {} if args.transport == 'stdio' else dict(host=args.host, port=args.port)
                server.run(transport=args.transport, **options)
            return 0
        else:
            value = load_catalog(args.catalog)
            if args.command == 'validate':
                result = dict(valid=True, records=len(value['records']), payload_sha256=value['payload_sha256'])
            elif args.command == 'check':
                result = check_sources(value, bindings(args.repo))
            elif args.command == 'search':
                result = search(value, args.query, args.evidence_kind, args.status, args.limit)
            elif args.command == 'fetch':
                result = fetch(value, args.id)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 2 if args.command == 'check' and not result['fresh'] else 0
    except (ValueError, OSError, KeyError, TypeError, ImportError) as e:
        print(json.dumps({'error': str(e)}), file=sys.stderr)
        return 1
