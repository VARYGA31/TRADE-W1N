import unittest
from unittest.mock import patch
import pulse as p


class Journal(unittest.TestCase):
    def setUp(self):
        self.db = p.connect(":memory:")
        self.data = {i:(100+i,101+i) for i in range(15)}
        self.prev = p.config.TELEGRAM_CHAT_ID
        p.config.TELEGRAM_CHAT_ID = ""

    def tearDown(self):
        p.config.TELEGRAM_CHAT_ID = self.prev
        self.db.close()

    def tick(self, i):
        return p.process(self.db,"BTC",self.data,i*60+3)

    def test_no_future_or_overwrite(self):
        self.data[14] = (114,90)
        self.assertFalse(self.tick(5))
        self.data[4] = (104,98)
        self.tick(5)
        self.assertEqual(len(self.tick(15)),1)
        self.assertFalse(self.tick(15))
        self.assertEqual(self.db.execute("SELECT prediction,outcome FROM trials").fetchall(),[(1,-1)])

    def test_gap(self):
        del self.data[3]
        self.tick(5)
        self.tick(6)
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials").fetchone()[0],0)

    def test_tie(self):
        self.tick(2)
        self.data[4] = (104,100)
        self.tick(5)
        self.assertIn("Ошибок 0 · пропусков 0 · равенств 1",p.stats(self.db))

    def test_skip(self):
        self.data[1] = (101,100)
        self.tick(2)
        self.tick(5)
        self.assertIn("пропусков 1",p.stats(self.db))

    def test_manual(self):
        self.tick(5)
        cmd = "/fact BTC 15 1970-01-01 03:00 ниже"
        self.assertNotIn("записано",p.manual(self.db,cmd,899))
        self.tick(15)
        p.manual(self.db,cmd,900)
        self.assertIn("1/1",p.stats(self.db))
        self.assertIn("0/1",p.stats(self.db))

    def test_private(self):
        def send(i,text,kind="private"):
            return p.command(self.db,dict(chat=dict(type=kind,id=i),text=text,**{"from":{"id":i}}),"abc")
        self.assertFalse(send(1,"abc","group"))
        self.assertFalse(send(2,"/start"))
        self.assertTrue(send(1,"abc"))
        self.assertFalse(send(2,"/pause"))
        self.assertEqual(p.get(self.db,"active"),"1")
        send(1,"Пауза")
        self.assertEqual(p.get(self.db,"active"),"0")

    def test_open_bar(self):
        rows = [[60000*i,"1","2","1","2",0,60000*i+59999,0] for i in (0,1)]
        with patch.object(p,"request",return_value=rows),patch.object(p.time,"time",return_value=80):
            self.assertEqual(list(p.market("BTC")[0]),[0])
        with patch.object(p,"request",return_value=rows),patch.object(p.time,"time",return_value=200):
            self.assertRaises(RuntimeError,p.market,"BTC")
