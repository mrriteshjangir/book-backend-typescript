"""Rewrite only a pre-backed-up path; keep user Git objects in volatile memory."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess

target = json.loads(Path('verified-history-target.json').read_text())
repo, removed_path = target['repository'], target['path']
if repo != os.environ['GITHUB_REPOSITORY'] or not repo.startswith('mrriteshjangir/') or repo.endswith('/backups'):
    raise RuntimeError('Unauthorized repository')
if removed_path not in ['.env', 'git.tx']:
    raise RuntimeError('Path outside reviewed scope')
allowed = set(target['encrypted_blob_ids'])
root = Path('/dev/shm/verified-history-purge')
shutil.rmtree(root, ignore_errors=True)
root.mkdir(mode=0o700)
gitdir = root / 'repo.git'
url = 'https://github.com/' + repo + '.git'
result = {'repository': repo, 'path': removed_path, 'backup_verified_locally': True, 'storage': 'tmpfs', 'pushed': False}

def run(args, **kwargs):
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, **kwargs)
    if p.returncode:
        raise RuntimeError('Git operation failed; no command output exposed')
    return p.stdout

def git(*args):
    return run(['git', '-C', str(gitdir), *args]).decode()

def controlled_refs():
    return dict(line.split(' ', 1) for line in git('for-each-ref', '--format=%(refname) %(objectname)', 'refs/heads', 'refs/tags').splitlines())

def remote_refs():
    out = run(['git', 'ls-remote', '--refs', '--heads', '--tags', url]).decode()
    return {line.split()[1]: line.split()[0] for line in out.splitlines()}

try:
    run(['git', 'clone', '--mirror', '--quiet', url, str(gitdir)])
    oldrefs = controlled_refs()
    if oldrefs != remote_refs():
        raise RuntimeError('Remote ref snapshot differs from clone')
    pull = subprocess.run(['git', '-C', str(gitdir), 'fetch', '--quiet', 'origin', '+refs/pull/*:refs/pull/*'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    pull_refs = git('for-each-ref', '--format=%(refname)', 'refs/pull').splitlines()
    result['github_pr_refs_require_separate_cleanup'] = pull_refs
    oldtrees = {ref: git('ls-tree', '-r', ref) for ref in oldrefs}
    # Reviewed targets have already removed the path from every current branch/tag tip.
    if any(any(line.split('\t', 1)[-1] == removed_path for line in tree.splitlines()) for tree in oldtrees.values()):
        raise RuntimeError('A current tip still uses this path; refusing functional change')
    commits = git('rev-list', '--all', '--', removed_path).splitlines()
    found = set()
    for commit in commits:
        for line in git('ls-tree', commit, '--', removed_path).splitlines():
            if line.split('\t', 1)[-1] == removed_path:
                found.add(line.split()[2])
    if not found:
        result['already_clean'] = True
    else:
        if not found.issubset(allowed):
            raise RuntimeError('Historical original lacks verified encrypted backup')
        result['verified_removed_blob_ids'] = sorted(found)
        git('filter-repo', '--force', '--invert-paths', '--path', removed_path, '--prune-empty', 'never')
        newrefs = controlled_refs()
        if set(newrefs) != set(oldrefs):
            raise RuntimeError('Ref set changed unexpectedly')
        if git('rev-list', '--all', '--', removed_path).strip():
            raise RuntimeError('Path remains reachable in rewritten local history')
        if any(git('ls-tree', '-r', ref) != oldtrees[ref] for ref in newrefs):
            raise RuntimeError('A current tip tree changed; refusing push')
        if remote_refs() != oldrefs:
            raise RuntimeError('Remote changed during verification; refusing push')
        token = os.environ['GH_REWRITE_TOKEN']
        env = os.environ.copy()
        auth = base64.b64encode(('x-access-token:' + token).encode()).decode()
        env.update({'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'http.https://github.com/.extraheader', 'GIT_CONFIG_VALUE_0': 'AUTHORIZATION: basic ' + auth})
        args = ['git', '-C', str(gitdir), 'push', '--atomic']
        args += ['--force-with-lease=' + ref + ':' + old for ref, old in oldrefs.items()]
        args += [url] + [sha + ':' + ref for ref, sha in newrefs.items()]
        run(args, env=env)
        result['pushed'] = True
        if remote_refs() != newrefs:
            raise RuntimeError('Remote ref verification failed after push')
        verify = root / 'verify.git'
        run(['git', 'clone', '--mirror', '--quiet', url, str(verify)])
        still_present = run(['git', '-C', str(verify), 'rev-list', '--branches', '--tags', '--', removed_path]).decode().strip()
        if still_present:
            raise RuntimeError('Fresh remote clone still reaches removed path')
        result.update({'tip_trees_unchanged': True, 'remote_refs_verified': True, 'fresh_clone_verified': True, 'old_refs': oldrefs, 'new_refs': newrefs})
except Exception as exc:
    result['error'] = str(exc)
    raise
finally:
    print('PURGE_RESULT=' + json.dumps(result), flush=True)
    shutil.rmtree(root, ignore_errors=True)
