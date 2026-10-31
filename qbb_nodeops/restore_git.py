"""Prepare Git metadata off-line; live changes use the existing file journal."""
import base64
from pathlib import Path
import shutil
import subprocess
from .git_tools import require_git
import uuid
from . import restore_materials as material, version_records as records


def prepare(row, payload, folder, current_path, network):
    source = row['source']
    evidence = records.restore_state_evidence(source)
    if not evidence['complete']:
        raise ValueError('git_state_not_recorded: create a new version record before Git restoration')
    commit = source['commit']
    if evidence.get('commit') != commit or evidence.get('head_mode') not in ('branch', 'detached'):
        raise ValueError('Invalid recorded Git HEAD evidence')
    repo = Path(folder) / 'git-state'
    repo.mkdir()
    original = Path(current_path) / '.git' if current_path else None
    original_binding = material.inventory(original) if original and original.exists() else None
    if original and original.exists():
        if not original.is_dir():
            raise ValueError('Linked Git worktrees are not supported')
        material.inventory(original)
        for name in ('commondir', 'objects/info/alternates', 'index.lock', 'shallow.lock',
                     'MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply'):
            if (original / name).exists():
                raise ValueError('Git repository needs manual review: ' + name)
        shutil.copytree(original, repo / '.git')
        if material.git(repo, 'config', '--get', 'core.bare') == 'true':
            raise ValueError('Bare repositories are not supported')
        # Copied config must not redirect commands into the live working tree.
        config = (repo / '.git' / 'config').read_text(encoding='utf-8')
        if any(token in config.lower() for token in ('worktree', '[include', '[filter ', 'hookspath')):
            raise ValueError('Git configuration redirects execution; manual review required')
    else:
        material.git(repo, 'init')
        material.git(repo, 'remote', 'add', 'origin', source['url'])
    try:
        material.git(repo, 'cat-file', '-e', commit + '^{commit}')
    except ValueError:
        prepared = payload.get('repository')
        if prepared:
            material.git(repo, '-c', 'protocol.file.allow=always', 'fetch', '--no-tags', '--', prepared, commit)
        elif network:
            material.git(repo, '-c', 'protocol.file.allow=never', '-c', 'protocol.ext.allow=never',
                         'fetch', '--no-tags', '--', source['url'], commit)
        else:
            raise ValueError('Recorded Git commit unavailable locally; network preparation required')
    for key, choices in (('core.autocrlf', ('true', 'false', 'input')), ('core.eol', ('native', 'lf', 'crlf'))):
        value = evidence.get('checkout_config', {}).get(key)
        if value is not None:
            if value.lower() not in choices:
                raise ValueError('Invalid recorded checkout configuration')
            material.git(repo, 'config', key, value.lower())
    branch = evidence.get('branch_ref')
    if evidence['head_mode'] == 'branch':
        if not isinstance(branch, str) or not branch.startswith('refs/heads/'):
            raise ValueError('Invalid recorded branch')
        material.git(repo, 'check-ref-format', branch)
        # Keep every original ref, plus an explicit recovery pointer before moving the target.
        if original:
            old = material.git(current_path, 'rev-parse', 'HEAD')
            material.git(repo, 'update-ref', 'refs/heads/nodeops-backup/' + uuid.uuid4().hex, old)
        material.git(repo, 'update-ref', branch, commit)
        material.git(repo, 'symbolic-ref', 'HEAD', branch)
        upstream = evidence.get('upstream_ref')
        name = branch[len('refs/heads/'):]
        for key in ('remote', 'merge'):
            # Missing config entries are harmless.
            try:
                material.git(repo, 'config', '--unset-all', 'branch.' + name + '.' + key)
            except ValueError:
                pass
        if upstream:
            if not upstream.startswith('refs/remotes/origin/'):
                raise ValueError('Only recorded origin upstreams are supported')
            material.git(repo, 'check-ref-format', upstream)
            material.git(repo, 'config', 'branch.' + name + '.remote', 'origin')
            material.git(repo, 'config', 'branch.' + name + '.merge', 'refs/heads/' + upstream[len('refs/remotes/origin/'):])
    else:
        material.git(repo, 'update-ref', '--no-deref', 'HEAD', commit)
    material.git(repo, 'read-tree', commit)
    patch = base64.b64decode(evidence.get('staged_patch', ''), validate=True)
    if patch:
        patch_path = Path(folder) / 'recorded-index.patch'
        patch_path.write_bytes(patch)
        material.git(repo, 'apply', '--cached', '--binary', '--whitespace=nowarn', str(patch_path.resolve()))
    # A conflicted index cannot be reconstructed by an ordinary patch.
    entries = base64.b64decode(evidence['index_entries_z'], validate=True)
    actual = subprocess.check_output([require_git(), '--no-optional-locks', '-C', str(repo), 'ls-files', '--stage', '-z'], timeout=30)
    if actual.rstrip(b'\0') != entries.rstrip(b'\0'):
        raise ValueError('Recorded index cannot be reconstructed safely')
    if original and material.inventory(original) != original_binding:
        raise ValueError('Git repository changed during preparation')
    payload.update(repository=str(repo), preserve_repository=False,
                   git_before=original_binding,
                   git_expected=evidence)
    return payload


def preflight(root, current, target, action, payload):
    if not payload or not payload.get('git_expected'):
        return
    if material.inventory(root / '.git') != payload['git_before']:
        raise ValueError('Git repository changed after preparation')
    actual = material.diff.tree(current, action['current_manifest']) if current else {}
    expected = material.diff.tree(target, action['target_manifest'])
    for rel, entry in (actual or {}).items():
        if not rel:
            continue
        path = root / rel
        if entry['type'] == 'file' and (not path.is_file() or material.files.hash_file(path) != entry['sha256']):
            raise ValueError('Managed file changed after preparation: ' + str(path))
        if entry['type'] == 'directory' and not path.is_dir():
            raise ValueError('Managed directory changed after preparation: ' + str(path))
    for rel, entry in expected.items():
        if not rel or rel in actual:
            continue
        path = root / rel
        if path.exists() and not (entry['type'] == 'directory' and path.is_dir()):
            raise ValueError('Unmanaged file blocks Git restoration: ' + str(path))


def verify(root, expected):
    """Verify live HEAD and index without changing them or executing a checkout."""
    observed = records.git_restore_state(root)
    for key in ('commit', 'head_mode', 'branch_ref', 'upstream_ref', 'index_entries_z'):
        if observed.get(key) != expected.get(key):
            raise ValueError('Git verification mismatch: ' + key + ' at ' + str(root))
    if 'checkout_config' in expected and observed['checkout_config'] != expected['checkout_config']:
        raise ValueError('Git verification mismatch: checkout configuration')
    if material.git(root, 'ls-files', '--unmerged'):
        raise ValueError('Git verification found an unmerged index: ' + str(root))
    return {'path': str(root), 'commit': observed['commit'], 'head_mode': observed['head_mode'],
            'branch_ref': observed['branch_ref'], 'upstream_ref': observed['upstream_ref'], 'status': 'verified'}
