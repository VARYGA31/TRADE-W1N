import unittest
import tempfile
from pathlib import Path
import pulse as p
import paper


class Demo(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"test.sqlite"
        self.db = p.connect(self.path)
        self.addCleanup(lambda: self.db.close())
        self.bars = {i:(100+i,101+i) for i in range(16)}
        self.key = ("BTC",5,0)

    def test_persistence_and_pause(self):
        p.process(self.db,"BTC",self.bars,123)
        self.db.close()
        self.db = p.connect(self.path)
        for _ in range(2):
            p.process(self.db,"BTC",self.bars,305,False)
        self.assertIn("5м • 1001",paper.account(self.db))
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials").fetchone()[0],1)
        self.assertIn("фильтр 1/1",paper.account(self.db,True))

    def test_level(self):
        def price(v,t,closing=False):
            return paper.price(self.db,self.key,v,t,closing)
        self.assertIn("положительная",price("NaN",0))
        price("110",100)
        self.assertIn("уже",price("120",111))
        self.assertIn("не изменён",price("130",120))
        p.process(self.db,"BTC",self.bars,123)
        self.assertIn("ещё",price("109",299,True))
        p.process(self.db,"BTC",self.bars,303)
        self.assertIn("ниже",price("109",303,True))
        scores = paper.account(self.db)
        self.assertIn("1001",scores)
        self.assertIn("999",scores)
        self.assertIn("равно",price("110.00",304,True))
        self.assertNotIn("999",paper.account(self.db))

    def test_independent_comparison(self):
        self.bars[1]=(101,100.9)
        p.process(self.db,"BTC",self.bars,125)
        p.process(self.db,"BTC",self.bars,303)
        self.assertIn("фильтр 1/1, последняя минута 0/1",paper.account(self.db,True))
