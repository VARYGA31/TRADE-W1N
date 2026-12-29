from unittest import TestCase
from unittest.mock import patch
from decimal import Decimal
import math
import charts
import pulse
from io import BytesIO
from PIL import Image


def sample(span=15):
    result=[]
    step=span*60000
    for i in range(121):
        o=50100+120*math.sin(i/4)
        c=o+35*math.cos(i/4)
        v=10+i%9
        result.append([i*step,o,max(o,c)+18,min(o,c)-23,c,v,(i+1)*step-1,v*o])
    return result


class Review(TestCase):
    def setUp(self):
        self.db=pulse.connect(":memory:")
        self.addCleanup(self.db.close)

    def test_graph(self):
        for span in (5,15):
            rows=sample(span)
            rows[-1][4]=999999
            bars=charts.closed(rows,span,120*span*60+2)
            self.assertEqual(len(bars),120)
            self.assertAlmostEqual(charts.curves(bars)[-1][1],
                sum(b[7] for b in rows[-21:-1])/sum(b[5] for b in rows[-21:-1]))
            png=charts.render("BTC",span,bars)
            self.assertEqual(Image.open(BytesIO(png)).size,(1080,690))
            body,boundary=charts.multipart(123,png)
            self.assertIn(png,body)
            self.assertTrue(body.endswith((boundary+"--\r\n").encode()))

    def test_bad_graph(self):
        for i in [51,119]:
            rows=sample()
            del rows[i]
            self.assertRaises(ValueError,charts.closed,rows,15,108002)
        rows=sample()
        rows[10][2]=float("nan")
        self.assertRaises(ValueError,charts.closed,rows,15,108002)

    def test_feed_and_audit(self):
        pulse.put(self.db,"active",1)
        bars={i:(Decimal(100+i),Decimal(101+i)) for i in range(35)}
        with patch.object(pulse,"market",return_value=(bars,35*60+3)):
            pulse.tick(self.db,35)
        self.assertEqual(pulse.get(self.db,"feed").count(" OK"),3)
        del bars[29]
        with patch.object(pulse,"market",return_value=(bars,35*60+5)):
            pulse.tick(self.db,35)
        self.assertIn("разрыв",pulse.get(self.db,"feed"))
        bars[44]=(144,145)
        with patch.object(pulse,"market",return_value=(bars,45*60+5)):
            pulse.tick(self.db,45)
        self.db.execute("INSERT INTO manual VALUES('BTC',15,30,-1)")
        self.assertIn("BTC 15м • 1/96 • без итога 0 • расхождения 1win 1/1",pulse.audit(self.db,45))

    def test_chart_command(self):
        with patch.object(pulse.config,"TELEGRAM_CHAT_ID","123"),patch.object(pulse,"chart",return_value=b"png") as chart:
            msg={"from":{"id":123},"chat":{"type":"private","id":123},"text":"График ETH 5"}
            self.assertEqual(pulse.command(self.db,msg,"pin"),b"png")
            chart.assert_called_once_with("ETH",5)
            msg["from"]["id"]=1
            self.assertIsNone(pulse.command(self.db,msg,"pin"))
