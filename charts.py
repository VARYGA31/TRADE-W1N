"""Closed Binance spot candles only. No live signals or decisions."""
from io import BytesIO
from datetime import datetime, timedelta, timezone
from math import isfinite
from secrets import token_hex

MSK = timezone(timedelta(hours=3))


def closed(rows, span, now):
    step = span * 60000
    end = int(now*1000)//step*step
    bars = []
    for r in rows:
        t = r[0]
        if t >= end:
            continue
        if t % step or r[6] != t+step-1:
            raise ValueError("invalid timestamps")
        o,h,l,c,v,q = (float(r[i]) for i in (1,2,3,4,5,7))
        if (not all(isfinite(x) for x in (o,h,l,c,v,q)) or min(v,q)<0
            or not 0<l<=min(o,c)<=max(o,c)<=h):
            raise ValueError("invalid candle")
        bars.append((t,o,h,l,c,v,q))
    if len(bars)<60 or any(b[0]!=end-(len(bars)-i)*step for i,b in enumerate(bars)):
        raise ValueError("stale or incomplete")
    return bars


def curves(bars):
    ema = bars[0][4]
    result = []
    for i,b in enumerate(bars):
        ema += (b[4]-ema)*2/10
        window = bars[max(0,i-19):i+1]
        volume = sum(x[5] for x in window)
        if not volume and i >= 19:
            raise ValueError("no volume")
        result.append((ema, sum(x[6] for x in window)/volume if volume else b[4]))
    return result


def render(asset,span,bars):
    from PIL import Image,ImageDraw,ImageFont
    values = curves(bars)[-36:]
    bars = bars[-36:]
    img = Image.new("RGB",(1080,690),"#101923")
    d = ImageDraw.Draw(img)
    light,muted,grid = "#eff6fc","#a2b7c8","#2a3948"
    gold,blue = "#ffca62","#85aeff"
    for name in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf","arial.ttf","DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(name,18)
            break
        except OSError:
            continue
    else:
        raise OSError("Установите шрифт DejaVu Sans или Arial")
    def label(x,y,s,size=18,color=muted):
        d.text((x,y),s,font=font.font_variant(size=size),fill=color)
    def clock(t,fmt):
        return datetime.fromtimestamp(t/1000,MSK).strftime(fmt)
    label(35,21,f"{asset} / USDT     {span} мин",32,light)
    label(35,68,"АСТРА    /    Binance    /    Закрытые свечи    /    МСК")
    def price(value):
        return format(value,",.2f").replace(","," ").replace(".",",")
    label(640,25,"Закрытие   "+price(bars[-1][4]),27,light)
    label(640,68,clock(bars[-1][0]+span*60000,"%d.%m.%Y    %H:%M"))
    label(35,115,"EMA 9",19,gold)
    label(149,115,"VWAP 20",19,blue)
    for i in range(350,385,12):
        d.line((i,127,i+6,127),muted,2)
    label(398,115,"Максимум и минимум за 36 свечей",19,muted)
    high,low=max(b[2] for b in bars),min(b[3] for b in bars)
    top=max(high,max(max(v) for v in values))
    bot=min(low,min(min(v) for v in values))
    pad=max((top-bot)*.08,top*.00001)
    top,bot=top+pad,bot-pad
    x=lambda i: 51+25*i
    y=lambda p: round(160+323*(top-p)/(top-bot))
    for j in range(6):
        p=bot+(top-bot)*j/5
        d.line((34,y(p),940,y(p)),grid,1)
        label(951,y(p)-10,price(p),16)
    for p in (low,high):
        for k in range(36,930,14):
            d.line((k,y(p),k+6,y(p)),muted,1)
    maxvol=max(1e-12,max(b[5] for b in bars))
    label(35,505,f"Объём  /  {asset}",17)
    for i,(t,o,h,l,c,v,q) in enumerate(bars):
        a=x(i)
        color="#36d6ae" if c>=o else "#ff7b82"
        d.line((a,y(h),a,y(l)),color,2)
        d.rectangle((a-7,y(max(o,c)),a+7,y(min(o,c))+1),color)
        if v:
            d.rectangle((a-7,615-round(80*v/maxvol),a+7,615),color)
        if i%5==0:
            label(a-19,634,clock(t,"%H:%M"),16)
    for j,color in enumerate((gold,blue)):
        d.line([(x(i),y(pair[j])) for i,pair in enumerate(values)],color,3)
    buf=BytesIO()
    img.save(buf,"PNG")
    return buf.getvalue()


def multipart(chat_id,png):
    boundary=token_hex(16)
    head=(f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n'
          f'{chat_id}\r\n--{boundary}\r\nContent-Disposition: form-data; name="photo"; '
          'filename="chart.png"\r\nContent-Type: image/png\r\n\r\n')
    return head.encode()+png+f"\r\n--{boundary}--\r\n".encode(),boundary
