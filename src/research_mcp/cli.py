"""Explicit commands; only export writes a catalog, never research sources."""
import argparse
import json
from pathlib import Path
import sys
from . import __version__
from .catalog import build_catalog, write_catalog, load_catalog, check_sources, parse
from .search import search, fetch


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
            p.add_argument('--transport', choices=['stdio', 'streamable-http'], default='stdio')
            p.add_argument('--host', default='127.0.0.1')
            p.add_argument('--port', type=int, default=8000)
    args = parser.parse_args(argv)
    try:
        if args.command == 'build':
            repos = bindings(args.repo)
            target = args.output.resolve()
            if any(target.is_relative_to(root) for root in repos.values()):
                raise ValueError('Catalog output must be outside source repositories')
            value = build_catalog(parse(args.project.read_bytes()), repos)
            write_catalog(value, args.output)
            result = dict(output=str(args.output), records=len(value['records']),
                          documents=len(value['documents']), external=len(value['external']),
                          payload_sha256=value['payload_sha256'], bytes=args.output.stat().st_size)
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
            else:
                from .server import create_server
                server = create_server(args.catalog)
                options = {} if args.transport == 'stdio' else dict(host=args.host, port=args.port)
                server.run(transport=args.transport, **options)
                return 0
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 2 if args.command == 'check' and not result['fresh'] else 0
    except (ValueError, OSError, KeyError, TypeError, ImportError) as e:
        print(json.dumps({'error': str(e)}), file=sys.stderr)
        return 1
