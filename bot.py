import os, time, json, logging
from urllib.parse import quote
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

def number(x): return float(x or 0)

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
        if not (20000<=cap<=500000 and liq>=15000 and vol>=5000 and buys+sells>=20 and pressure>=.65 and 0<change<=40 and 0<=age<=168 and price>0): continue
        if not security(mint): continue
        symbol=p['baseToken'].get('symbol','UNKNOWN')
        category='EARLY PAIR' if age<=6 else 'TRENDING PAIR'
        phantom='https://phantom.app/ul/browse/'+quote('https://jup.ag/swap/SOL-'+mint,safe='')+'?ref='+quote('https://jup.ag',safe='')
        send(f'V-SNIPER | {category} | SPECULATIVE WATCH\n{symbol} / SOLANA\nMarket cap: ${cap:,.0f}\nLiquidity: ${liq:,.0f}\n5m volume: ${vol:,.0f}\nBuy transaction share: {pressure:.0%}\nReference entry: ${price:.10g}\nT1: ${price*1.25:.10g}\nT2: ${price*1.5:.10g}\nT3: ${price*2:.10g}\nRisk alert: ${price*.85:.10g}\nMint: {mint}\nhttps://dexscreener.com/solana/{p["pairAddress"]}\nOpen Jupiter in Phantom: {phantom}\nNot a safety guarantee. Manual verification required.')
        state['seen'][mint]=time.time(); state['active'][mint]={'pair':p['pairAddress'],'symbol':symbol,'entry':price,'targets':[],'start':time.time()}; save()

def monitor():
    for mint,a in list(state['active'].items()):
        try:
            if time.time()-a['start']>86400: del state['active'][mint]; save(); continue
            data=get(DEX+'/latest/dex/pairs/solana/'+a['pair']); pairs=data.get('pairs') or []
            if not pairs: continue
            p=pairs[0]; price=number(p.get('priceUsd')); liq=number((p.get('liquidity') or {}).get('usd'))
            if price<=0: continue
            gain=price/a['entry']-1
            if gain<=-.15 or liq<7500:
                send(f'V-SNIPER | RISK EXIT ALERT\n{a["symbol"]}: {gain:+.1%}\nPrice ${price:.10g}; liquidity ${liq:,.0f}\nExecution not guaranteed.'); del state['active'][mint]; save(); continue
            for target in (.25,.5,1):
                if gain>=target and target not in a['targets']:
                    send(f'V-SNIPER | TARGET +{target:.0%} REACHED\n{a["symbol"]}: {gain:+.1%}\nObserved price ${price:.10g}'); a['targets'].append(target); save()
            if 1 in a['targets']: del state['active'][mint]; save()
        except Exception as e: logging.warning('Monitor error: %s',type(e).__name__)

if __name__=='__main__':
    send('V-SNIPER online. Speculative signals only; no orders are placed.')
    while True:
        try: scan()
        except Exception as e: logging.warning('Scan error: %s',type(e).__name__)
        monitor(); time.sleep(60)
