"""Run isolated Git restore regressions plus the real portable updater matrix."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--updater-python', type=Path, required=True)
    parser.add_argument('--updater-script', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    for path in (args.updater_python, args.updater_script):
        if not path.is_file(): parser.error('Missing updater prerequisite: ' + str(path))
    root = Path(__file__).resolve().parent
    env = dict(os.environ, NODEOPS_UPDATER_PYTHON=str(args.updater_python.resolve()),
               NODEOPS_UPDATER_SCRIPT=str(args.updater_script.resolve()), PYTHONIOENCODING='utf-8')
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    groups = []
    for pattern in ('test_git_restore_state.py', 'test_restore_git.py', 'test_phase1_snapshot.py', 'test_zip_restore.py', 'test_phase3_restore.py', 'test_restore_update_compat.py'):
        command = [sys.executable, '-B', '-m', 'unittest', 'discover', '-s', str(root), '-p', pattern]
        result = subprocess.run(command, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=240)
        output = result.stdout + result.stderr
        count = re.search(r'Ran (\d+) tests?', output)
        passed = result.returncode == 0 and count is not None and 'skipped=' not in output
        groups.append({'suite': pattern, 'passed': passed, 'exit_code': result.returncode,
                       'tests': int(count[1]) if count else 0, 'output': output})
        print(pattern + '\n' + output, flush=True)
    for filename in ('test_git_restore_result_ui.cjs', 'test_phase4_ui.cjs'):
        result = subprocess.run(['node', str(root / filename)], env=env, capture_output=True,
                                text=True, encoding='utf-8', errors='replace', timeout=60)
        output = result.stdout + result.stderr
        groups.append({'suite': filename, 'passed': result.returncode == 0,
                       'exit_code': result.returncode, 'tests': 0, 'output': output})
        print(filename + '\n' + output, flush=True)
    report = {'passed': all(g['passed'] for g in groups), 'tests': sum(g['tests'] for g in groups),
              'updater_script': str(args.updater_script.resolve()),
              'updater_sha256': hashlib.sha256(args.updater_script.read_bytes()).hexdigest(),
              'updater_python': str(args.updater_python.resolve()),
              'scope': 'Disposable instances and local bare remotes; installed ComfyUI unchanged.', 'groups': groups}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'tests': report['tests'], 'report': str(args.output.resolve())}), flush=True)
    return 0 if report['passed'] else 1

if __name__ == '__main__': raise SystemExit(main())
