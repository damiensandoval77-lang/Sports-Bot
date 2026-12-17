import unittest
from scripts.memory_branch_evidence import ROOT_SHA,verify_memory_branch

class MemoryBranchTests(unittest.TestCase):
    def test_exact_branch_proof_and_fail_closed(self):
        head="a"*40; tree="b"*40
        data={
            "/git/commits/"+ROOT_SHA:{"sha":ROOT_SHA,"parents":[]},
            "/git/commits/"+head:{"sha":head,"tree":{"sha":tree}},
            "/compare/"+ROOT_SHA+"..."+head:{"status":"ahead","behind_by":0,"merge_base_commit":{"sha":ROOT_SHA}},
            "/git/trees/"+tree:{"sha":tree,"truncated":False,"tree":[
                {"path":name,"mode":"100644","type":"blob","sha":"c"*40}
                for name in ("latest.json","memory.json")]}}
        get=lambda path,**kwargs:data[path]
        self.assertEqual(verify_memory_branch(get,head)["divergence"],"VERIFIED_ISOLATED_DATA_BRANCH")
        data["/git/trees/"+tree]["tree"].append({"path":"code.py","mode":"100644","type":"blob","sha":"d"*40})
        with self.assertRaises(ValueError): verify_memory_branch(get,head)
        data["/git/trees/"+tree]["tree"].pop()
        data["/git/commits/"+ROOT_SHA]["parents"]=[{"sha":"d"*40}]
        with self.assertRaises(ValueError): verify_memory_branch(get,head)
