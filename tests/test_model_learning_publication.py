import subprocess
import tempfile
import unittest
from pathlib import Path
from scripts.publish_sports_snapshot import publish


class Publication(unittest.TestCase):
    def test_real_concurrent_pushes(self):
        for kind,path,remote,expected in (
                ("learning","docs/model_learning.json","docs/nba_scoreboard_independent.json",0),
                ("learning","docs/model_learning.json","docs/injury_context.json",75),
                ("learning","docs/model_learning.json","docs/model_learning.json",75),
                ("learning","docs/slip_value.json","docs/nba_scoreboard_independent.json",0),
                ("learning","data/model_lab/slips.json","data/model_lab/payout_quotes.json",75),
                ("learning","docs/market_intelligence.json","docs/nba_scoreboard_independent.json",0),
                ("learning","data/model_lab/market_learning.json","docs/market_quote_collection.json",75),
                ("learning","data/model_lab/market_learning.json","data/model_lab/market_quotes.json",75),
                ("comparisons","docs/nba_current_comparison_status.json","docs/nba_player_tracking_independent.json",0),
                ("comparisons","docs/nba_current_comparison_status.json","docs/nba_odds_github_board.json",75),
                ("learning","docs/unreviewed.json","docs/news.json",75)):
            with self.subTest(remote=remote),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                def git(repo,*args):
                    return subprocess.check_output(["git","-c","user.name=test","-c","user.email=t@example.org",
                                                    *args],cwd=repo,text=True,stderr=subprocess.PIPE)
                def commit(repo,key,value):
                    dest=repo/key
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    dest.write_text(value)
                    git(repo,"add",key)
                    git(repo,"commit","-m",value)
                git(root,"init","-b","main","writer")
                a=root/"writer"
                commit(a,"docs/base.json","base")
                git(root,"clone","--bare","writer","origin")
                git(a,"remote","add","origin",(root/"origin").as_uri())
                git(root,"clone","--depth=1",(root/"origin").as_uri(),"bot")
                b=root/"bot"
                git(b,"config","user.name","test")
                git(b,"config","user.email","t@example.org")
                commit(b,path,"model")
                commit(a,remote,"external")
                git(a,"push","origin","main")
                self.assertEqual(publish(kind,b),expected)
                self.assertEqual(git(root/"origin","show","main:"+remote),"external")
                if not expected:self.assertEqual(git(root/"origin","show","main:"+path),"model")
