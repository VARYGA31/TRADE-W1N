from unittest import TestCase
from unittest.mock import patch
import history as h
import pulse


def rows(n):
    return [[t*60000,100,101+t%23/100,99,100,1,t*60000+59999,100] for t in range(n)]


class History(TestCase):
    def setUp(self):
        self.db = pulse.connect(":memory:")
        self.addCleanup(self.db.close)

    def test_roundtrip(self):
        bars=h.Bars(rows(26),25*60+2)
        with patch.object(pulse,"market",return_value=(bars,25*60+2)):
            pulse.tick(self.db,25)
            pulse.tick(self.db,25)
        self.assertIn("BTC • 25",h.report(self.db))
        self.assertNotIn(25,bars)
        self.assertEqual(len(h.samples(self.db,"BTC",5,1440)[1]),1)
        self.db.execute("DELETE FROM candles WHERE t=10")
        self.assertEqual(h.samples(self.db,"BTC",5,1440)[1],[])

    def test_invalid(self):
        data=rows(1)
        data[0][3]=102
        self.assertRaises(ValueError,h.Bars,data,120)
        self.assertRaises(ValueError,h.Bars,rows(1)*2,120)

    def test_holdout(self):
        end=4*h.DAY
        h.save(self.db,"BTC",h.Bars(rows(end+20),60*(end+20)))
        before,_=h.samples(self.db,"BTC",15,end)
        self.db.execute("UPDATE candles SET h='109' WHERE t>=?",(end-h.DAY,))
        after,test=h.samples(self.db,"BTC",15,end)
        self.assertEqual(before,after)
        self.assertEqual(len(test),96)
        self.assertEqual(test[0][0][0],after[-1][1])
        for i in range(2):
            h.daily(self.db,["BTC"],end+15)
        self.assertEqual(self.db.execute("SELECT count(*) FROM range_runs").fetchone()[0],2)
        self.assertIn("тест 288",h.report(self.db))
        self.assertIn("тест 96",h.report(self.db))
