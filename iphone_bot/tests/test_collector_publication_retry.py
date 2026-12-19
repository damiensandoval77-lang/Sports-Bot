"""Publication races must not repeat provider collection or hide Git errors."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from iphone_bot import nba_odds_github_collector as collector


def result(code=0,stderr=""):
    return SimpleNamespace(returncode=code,stderr=stderr,stdout="")


class CollectorPublicationRetryTests(unittest.TestCase):
    def publish(self,push_results,rebase_result=None):
        self.calls=[]
        def git(*args,**kwargs):
            self.calls.append(args)
            if args[0]=="push":return push_results.pop(0)
            if args[:2]==("rebase","origin/main"):return rebase_result or result()
            return result()
        with tempfile.TemporaryDirectory() as directory,contextlib.ExitStack() as stack:
            root=Path(directory);(root/"docs").mkdir()
            for name,value in (("ROOT",root),("BOARD",root/"docs/board.json")):
                stack.enter_context(patch.object(collector,name,value))
            stack.enter_context(patch.object(collector,"git",side_effect=git))
            stack.enter_context(patch.object(collector,"freeze_board",return_value=root/"frozen.json"))
            stack.enter_context(patch.object(collector,"archive_quotes",return_value=[]))
            stack.enter_context(patch.object(collector,"save_collections",return_value=[]))
            provider=stack.enter_context(patch.object(collector,"request",side_effect=AssertionError("publication cannot collect")))
            output=stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            try:
                collector.persist({"quotes":[]})
            finally:
                provider.assert_not_called()
                self.output=output.getvalue()

    def test_snapshot_is_pushed_after_the_third_successful_rebase(self):
        self.publish([result(1,"! [rejected] HEAD -> main (fetch first)") for _ in range(3)]+[result()])
        self.assertEqual(sum(args[0]=="push" for args in self.calls),4)
        self.assertEqual(sum(args==("fetch","origin","main") for args in self.calls),3)
        self.assertEqual(sum(args==("rebase","origin/main") for args in self.calls),3)
        self.assertEqual(self.calls[-1],("push","origin","HEAD:main"))
        self.assertIn("fetch first",self.output)
        self.assertNotIn("--force",str(self.calls))

    def test_exhausted_pushes_and_conflicts_still_fail_closed(self):
        with self.assertRaisesRegex(RuntimeError,"after four pushes; no retry of provider"):
            self.publish([result(1,"remote: permission denied") for _ in range(4)])
        self.assertEqual(sum(args[0]=="push" for args in self.calls),4)
        self.assertEqual(sum(args[0]=="fetch" for args in self.calls),3)
        with self.assertRaisesRegex(RuntimeError,"publication conflict; no retry of provider"):
            self.publish([result(1,"non-fast-forward")],result(1,"CONFLICT in board.json"))
        self.assertEqual(sum(args[0]=="push" for args in self.calls),1)
        self.assertEqual(self.calls[-1],("rebase","--abort"))
        self.assertIn("CONFLICT",self.output)

    def test_git_network_timeout_is_bounded_and_redacted(self):
        import subprocess
        with patch.object(collector.subprocess,"run",side_effect=subprocess.TimeoutExpired(
                ["git","push","credential-secret"],60,output="private",stderr="private")) as run:
            result=collector.git("push","origin","HEAD:main",check=False)
            self.assertEqual(result.returncode,124)
            self.assertIn("timed out",collector.git_failure_detail(result))
            self.assertNotIn("private",collector.git_failure_detail(result))
            self.assertEqual(run.call_args.kwargs["timeout"],collector.GIT_COMMAND_TIMEOUT)
            with self.assertRaisesRegex(RuntimeError,"timed out"):
                collector.git("fetch","origin","main")

    def test_git_details_are_bounded_and_redact_credentials(self):
        message=("x"*2000+"\nremote: https://name:secret@github.com/owner/repo?token=query-secret&key=other-secret\n"
                 "ssh://git:private-secret@github.com/owner/repo#fragment-secret\n"
                 "authorization: Basic QWxhZGRpbjpvcGVu\n"
                 "Authorization=header-secret\nBearer standalone-secret\n"
                 "fatal ghp_abcdef1234 github_pat_abc_123\npermission denied")
        detail=collector.git_failure_detail(result(1,message))
        self.assertLessEqual(len(detail),1600)
        self.assertIn("permission denied",detail)
        for secret in ("name:secret","QWxhZGRpbjpvcGVu","ghp_abcdef1234","github_pat_abc_123",
                       "query-secret","other-secret","private-secret","fragment-secret","header-secret","standalone-secret"):
            self.assertNotIn(secret,detail)
        self.assertIn("[redacted]",detail)


if __name__=="__main__":
    unittest.main()
