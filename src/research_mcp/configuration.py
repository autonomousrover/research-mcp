"""Explicit, backed-up migration from global to trusted project MCP configuration."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tomllib


HEADER = '[mcp_servers.research-mcp]'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def remove_registration(text):
    parsed = tomllib.loads(text)
    existing = parsed.get('mcp_servers', {}).get('research-mcp')
    if existing is None:
        return text, None
    if existing.get('command') and Path(existing['command']).is_absolute():
        existing['command'] = str(Path(existing['command']).resolve())
    if isinstance(existing.get('args'), list) and len(existing['args']) >= 2 and existing['args'][0] == 'serve':
        existing['args'][1] = str(Path(existing['args'][1]).resolve())
    # Refuse complex/custom registrations rather than silently lose environment/tool policy.
    if set(existing) - {'command', 'args', 'enabled', 'startup_timeout_sec', 'tool_timeout_sec'}:
        raise ValueError('Custom research-mcp fields require an explicit merge')
    match = re.search(r'(?m)^\[mcp_servers\.research-mcp\][ \t]*(?:#.*)?\n', text)
    if not match:
        raise ValueError('Research MCP table uses unsupported spelling; merge it explicitly')
    following = re.search(r'(?m)^\[', text[match.end():])
    end = match.end() + following.start() if following else len(text)
    return text[:match.start()] + text[end:], existing


def configure(projects, executable, catalog, user_config, apply=False):
    executable, catalog, user_config = map(lambda p: Path(p).resolve(), (executable, catalog, user_config))
    if not executable.is_file() or not catalog.is_file():
        raise ValueError('Executable and catalog must exist')
    desired = dict(command=str(executable), args=['serve', str(catalog), '--transport', 'stdio'], enabled=True)
    block = HEADER + '\ncommand = ' + json.dumps(str(executable)) + '\nargs = ' + json.dumps(desired['args']) + '\nenabled = true\n'
    before_user = user_config.read_bytes() if user_config.exists() else b''
    after_user, previous = remove_registration(before_user.decode())
    if previous:
        for key in ('command', 'args'):
            if previous.get(key) != desired[key]:
                raise ValueError('Existing global research-mcp target differs; refusing automatic migration')
        for key in ('startup_timeout_sec', 'tool_timeout_sec'):
            if key in previous:
                desired[key] = previous[key]
                block += f'{key} = {previous[key]}\n'
    changes = []
    for root in dict.fromkeys(Path(p).resolve() for p in projects):
        if not root.is_dir():
            raise ValueError('Project directory must exist: ' + str(root))
        target = root / '.codex/config.toml'
        if target.is_symlink() or target.parent.is_symlink():
            raise ValueError('Project configuration must not be a symlink')
        before = target.read_bytes() if target.exists() else None
        text, existing = remove_registration((before or b'').decode())
        if existing and any(existing.get(k) != desired[k] for k in ('command', 'args', 'enabled')):
            raise ValueError('Existing project research-mcp configuration differs: ' + str(target))
        after = (text.rstrip() + '\n\n' + block).lstrip().encode() if not existing else before
        tomllib.loads(after.decode())
        if after != before:
            changes.append((target, before, after))
    if after_user.encode() != before_user:
        # Scoped entries are written before disabling global registration.
        changes.append((user_config, before_user, after_user.encode()))
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    results = []
    for path, before, after in changes:
        results.append(dict(path=str(path), before_sha256=sha(before) if before is not None else None,
                            after_sha256=sha(after), backup=str(path) + '.pre-mcp-lifecycle-' + stamp if before is not None else None))
    if apply:
        written = []
        try:
            for (path, before, after), result in zip(changes, results):
                if (path.read_bytes() if path.exists() else None) != before:
                    raise ValueError('Config changed after planning: ' + str(path))
                path.parent.mkdir(parents=True, exist_ok=True)
                if before is not None:
                    with open(result['backup'], 'xb', opener=lambda p, f: os.open(p, f, 0o600)) as stream:
                        stream.write(before)
                temporary = path.with_name(path.name + '.mcp-' + stamp)
                with open(temporary, 'xb', opener=lambda p, f: os.open(p, f, 0o600)) as stream:
                    stream.write(after)
                os.replace(temporary, path)
                written.append((path, before))
        except Exception:
            for path, before in reversed(written):
                if before is None:
                    path.unlink()
                else:
                    path.write_bytes(before)
            raise
    return dict(applied=apply, changes=results, registration=desired,
                note='Existing client connections are preserved. Trusted new sessions read project config.')
