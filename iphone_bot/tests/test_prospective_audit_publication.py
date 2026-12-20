"""Exercise the research audit publisher against a genuinely moving Git remote."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

PUBLISHER=Path(__file__).resolve().parents[2]/"scripts/publish_nba_prospective_audit.sh"
REPORT="docs/nba_prospective_comparison_audit.json"
RECENT="docs/nba_research_recent_results.json"


def git(cwd,*args):
    return subprocess.run(["git",*args],cwd=cwd,check=True,capture_output=True,text=True).stdout.strip()


class AuditPublicationRaceTests(unittest.TestCase):
    def test_recomputes_after_three_non_fast_forward_rejections(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            remote, other, audit=(root/x for x in ("remote.git","other","audit"))
            git(root,"init","--bare","--initial-branch=main",str(remote))
            git(root,"clone",str(remote),str(other))
            git(other,"config","user.name","Test")
            git(other,"config","user.email","test@example.invalid")
            (other/"docs").mkdir()
            (other/"iphone_bot").mkdir()
            (other/"iphone_bot/nba_prospective_comparisons.py").write_text(
                'from pathlib import Path\n'
                'Path("docs/nba_prospective_comparison_audit.json").write_text(Path("receipt.txt").read_text())\n'
                'Path("docs/nba_research_recent_results.json").write_text(Path("receipt.txt").read_text())\n')
            (other/"receipt.txt").write_text("initial")
            (other/REPORT).write_text("prior audit")
            git(other,"add",".")
            git(other,"commit","-m","original evidence")
            git(other,"push","origin","HEAD:main")
            git(root,"clone",str(remote),str(audit))
            git(audit,"config","user.name","Test")
            git(audit,"config","user.email","test@example.invalid")
            hook=audit/".git/hooks/pre-push"
            source=shlex.quote(str(other))
            hook.write_text('#!/bin/sh\nset -eu\n'
                f'cd {source}\n'
                'n=$(cat .git/test_push_count 2>/dev/null || printf 0)\n'
                '[ "$n" -lt 3 ] || exit 0\n'
                'n=$((n+1)); printf %s "$n" > .git/test_push_count\n'
                'printf "verified cached final %s" "$n" > receipt.txt\n'
                'git add receipt.txt\n'
                'git commit -m "real independent publisher advances main"\n'
                'git push origin HEAD:main\n')
            hook.chmod(0o755)
            nosleep=root/"sleep"
            nosleep.write_text("#!/bin/sh\nexit 0\n")
            nosleep.chmod(0o755)
            env={**os.environ,"PATH":str(root)+os.pathsep+os.environ["PATH"]}
            result=subprocess.run(["bash",str(PUBLISHER)],cwd=audit,env=env,
                                  text=True,capture_output=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual(result.stderr.count("failed to push some refs"),3)
            self.assertEqual(git(remote,"show","main:"+REPORT),"verified cached final 3")
            self.assertEqual(git(remote,"show","main:"+RECENT),"verified cached final 3")
            self.assertEqual(git(remote,"show","main:receipt.txt"),"verified cached final 3")
            before=git(remote,"rev-parse","main")
            again=subprocess.run(["bash",str(PUBLISHER)],cwd=audit,env=env,
                                 text=True,capture_output=True,timeout=20)
            self.assertEqual(again.returncode,0,again.stdout+again.stderr)
            self.assertEqual(git(remote,"rev-parse","main"),before)
