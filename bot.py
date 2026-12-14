import os, time, json, logging
from urllib.parse import quote, urlencode
from datetime import datetime, timezone
import math
from pathlib import Path
import requests
from dotenv import load_dotenv
load_dotenv()
TOKEN=os.environ['TELEGRAM_BOT_TOKEN']
CHAT=os.environ['TELEGRAM_CHAT_ID']
DEX='https://api.dexscreener.com'
STATE=Path(os.getenv('STATE_FILE','state.json'))
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
state=json.loads(STATE.read_text()) if STATE.exists() else {'seen':{},'active':{}}

def save():
    tmp=STATE.with_suffix('.tmp'); tmp.write_text(json.dumps(state)); tmp.replace(STATE)

def get(url):
    r=requests.get(url,timeout=20); r.raise_for_status(); return r.json()

def send(message):
    r=requests.post(f'https://api.telegram.org/bot{TOKEN}/sendMessage',json={'chat_id':CHAT,'text':message,'disable_web_page_preview':True},timeout=20)
    if not r.ok or not r.json().get('ok'): raise RuntimeError('Telegram delivery failed: '+str(r.status_code))

def number(x):
    try:
        n=float(x or 0)
        return n if math.isfinite(n) else 0
    except (ValueError, TypeError): return 0

state.setdefault('closed', [])
state.setdefault('report_day', '')
JUP_KEY=os.getenv('JUPITER_API_KEY','')

def jup(path, params):
    r=requests.get('https://api.jup.ag'+path, params=params,
                   headers={'x-api-key':JUP_KEY} if JUP_KEY else {}, timeout=20)
    r.raise_for_status(); return r.json()

def audit_ok(t):
    a=t.get('audit') or {}
    return (a.get('mintAuthorityDisabled') is True and a.get('freezeAuthorityDisabled') is True
            and a.get('isSus') is not True and isinstance(a.get('topHoldersPercentage'),(int,float))
            and 0<=a['topHoldersPercentage']<=30 and number(t.get('organicScore'))>=60)

def shield_ok(warnings):
    return isinstance(warnings,list) and all(w.get('type') in ('NOT_VERIFIED','NEW_LISTING') and str(w.get('severity','')).lower()!='critical' for w in warnings)

def jupiter_screen(mint):
    try:
        tokens=jup('/tokens/v2/search',{'query':mint})
        t=next((x for x in tokens if x.get('id')==mint),{})
        if not audit_ok(t): return None
        time.sleep(2.1)
        warnings=jup('/ultra/v1/shield',{'mints':mint}).get('warnings',{}).get(mint)
        if not shield_ok(warnings): return None
        return t,warnings
    except Exception as e:
        logging.warning('Jupiter screening unavailable; skipping candidate: %s',type(e).__name__)
        return None
    finally: time.sleep(2.1)

def score(liq,vol,pressure,organic,holders):
    return round(25*min(liq/60000,1)+20*min(vol/20000,1)+15*min(pressure/.8,1)+25*min(organic/100,1)+15*(1-holders/100))

def close_paper(mint,a,gain,reason):
    state['closed'].append({'time':time.time(),'gain':gain,'reason':reason,'symbol':a['symbol']})
    del state['active'][mint]; save()

def daily_report():
    day=datetime.now(timezone.utc).date().isoformat()
    if state['report_day']==day: return
    rows=[r for r in state['closed'] if time.time()-r['time']<=86400]
    known=[r['gain'] for r in rows if r['gain'] is not None]
    wins=sum(g>0 for g in known)
    send(f'V-SNIPER V3 | DAILY PAPER REPORT (rolling 24h UTC)\nClosed: {len(rows)} | Unpriced: {len(rows)-len(known)}\nWins: {wins}/{len(known)} | Open: {len(state["active"])}\nMean gross return: {sum(known)/len(known):+.1%}' if known else f'V-SNIPER V3 | DAILY PAPER REPORT\nNo priced closures in last 24h. Open: {len(state["active"])}; unpriced: {len(rows)}')
    state['report_day']=day; save()


def security(mint):
    try:
        report=get(f'https://api.rugcheck.xyz/v1/tokens/{mint}/report/summary')
        if report.get('rugged') is True: return False
        if not isinstance(report.get('risks'),list): return False
        return not any(str(r.get('level','')).lower() in ('danger','critical') for r in report['risks'])
    except Exception: return False

def scan():
    candidates=[]
    for endpoint in ('/token-profiles/latest/v1','/token-boosts/latest/v1'):
        try:
            candidates.extend(p['tokenAddress'] for p in get(DEX+endpoint) if p.get('chainId')=='solana')
        except Exception as e: logging.warning('Discovery source unavailable: %s',type(e).__name__)
    # Search indexed Pump.fun pairs; this is not a complete launch feed.
    try:
        for p in get(DEX+'/latest/dex/search?q=pump.fun').get('pairs',[]):
            if p.get('chainId')=='solana': candidates.append(p['baseToken']['address'])
    except Exception as e: logging.warning('Pump search unavailable: %s',type(e).__name__)
    mints=list(dict.fromkeys(candidates))[:90]
    if not mints: return
    pairs=[]
    for i in range(0,len(mints),30):
        pairs.extend(get(DEX+'/tokens/v1/solana/'+','.join(mints[i:i+30])))
    best={}
    for p in pairs:
        mint=p.get('baseToken',{}).get('address')
        if mint not in mints: continue
        liq=number((p.get('liquidity') or {}).get('usd'))
        if mint not in best or liq>number((best[mint].get('liquidity') or {}).get('usd')): best[mint]=p
    for mint,p in best.items():
        if mint in state['seen']: continue
        cap=number(p.get('marketCap')); liq=number((p.get('liquidity') or {}).get('usd'))
        vol=number((p.get('volume') or {}).get('m5')); price=number(p.get('priceUsd'))
        tx=(p.get('txns') or {}).get('m5') or {}; buys=number(tx.get('buys')); sells=number(tx.get('sells'))
        pressure=buys/max(1,buys+sells); change=number((p.get('priceChange') or {}).get('m5'))
        age=(time.time()*1000-number(p.get('pairCreatedAt')))/3600000
        if not (20000<=cap<=500000 and liq>=15000 and vol>=5000 and buys+sells>=20 and pressure>=.65 and 0<change<=20 and 0<=age<=168 and price>0): continue
        if number((p.get('priceChange') or {}).get('h1'))>80: continue
        if not security(mint): continue
        screened=jupiter_screen(mint)
        if screened is None: continue
        t,warnings=screened
        organic=number(t.get('organicScore')); holders=t['audit']['topHoldersPercentage']
        rating=score(liq,vol,pressure,organic,holders)
        if rating<65: continue
        symbol=p['baseToken'].get('symbol','UNKNOWN')
        category='EARLY PAIR' if age<=6 else 'TRENDING PAIR'
        phantom='https://phantom.app/ul/browse/'+quote('https://jup.ag/swap?'+urlencode({'inputMint':'So11111111111111111111111111111111111111112','outputMint':mint}),safe='')+'?ref='+quote('https://jup.ag',safe='')
        send(f'V-SNIPER V3 | {category} | SPECULATIVE WATCH\n{symbol} / SOLANA\nScore: {rating}/100 (heuristic)\nOrganic score: {organic:.0f}\nTop holders: {holders:.1f}%\nShield flags: {", ".join(w["type"] for w in warnings) or "none reported"}\nMarket cap: ${cap:,.0f}\nLiquidity: ${liq:,.0f}\n5m volume: ${vol:,.0f}\nBuy transaction share: {pressure:.0%}\nReference entry: ${price:.10g}\nT1: ${price*1.25:.10g}\nT2: ${price*1.5:.10g}\nT3: ${price*2:.10g}\nRisk alert: ${price*.85:.10g}\nMint: {mint}\nhttps://dexscreener.com/solana/{p["pairAddress"]}\nOpen Jupiter in Phantom: {phantom}\nNot a safety guarantee. Manual verification required.')
        state['seen'][mint]=time.time(); state['active'][mint]={'pair':p['pairAddress'],'symbol':symbol,'entry':price,'targets':[],'start':time.time()}; save()

def monitor():
    for mint,a in list(state['active'].items()):
        try:
            expired=time.time()-a['start']>86400
            data=get(DEX+'/latest/dex/pairs/solana/'+a['pair']); pairs=data.get('pairs') or []
            if not pairs:
                if expired: close_paper(mint,a,None,"unpriced expiry")
                continue
            p=pairs[0]; price=number(p.get('priceUsd')); liq=number((p.get('liquidity') or {}).get('usd'))
            if price<=0:
                if expired: close_paper(mint,a,None,"unpriced expiry")
                continue
            gain=price/a['entry']-1
            if gain<=-.15 or liq<7500:
                send(f'V-SNIPER | RISK EXIT ALERT\n{a["symbol"]}: {gain:+.1%}\nPrice ${price:.10g}; liquidity ${liq:,.0f}\nExecution not guaranteed.'); close_paper(mint,a,gain,"risk exit"); continue
            for target in (.25,.5,1):
                if gain>=target and target not in a['targets']:
                    send(f'V-SNIPER | TARGET +{target:.0%} REACHED\n{a["symbol"]}: {gain:+.1%}\nObserved price ${price:.10g}'); a['targets'].append(target); save()
            if 1 in a['targets']: close_paper(mint,a,gain,'final target')
            elif expired: close_paper(mint,a,gain,'24h expiry')
        except Exception as e: logging.warning('Monitor error: %s',type(e).__name__)

if __name__=='__main__':
    send('V-SNIPER V3 online. Paper tracking only; no orders are placed. Strict Jupiter screening enabled.')
    if not JUP_KEY: logging.warning('JUPITER_API_KEY missing; Shield may reject requests; no unchecked signals.')
    while True:
        try: scan()
        except Exception as e: logging.warning('Scan error: %s',type(e).__name__)
        monitor()
        try: daily_report()
        except Exception as e: logging.warning('Report error: %s',type(e).__name__)
        time.sleep(60)
