import json, time
from pathlib import Path
import requests, numpy as np, pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier
from lightgbm import LGBMClassifier
from catboost import CatBoostClassifier

# 1=LightGBM, 2=XGBoost, 3=CatBoost,
# 4=Random Forest, 5=Logistic Regression, 6=MLP. Strict unanimous vote.
COMBOS={"A":[1,2,3],"B":[1,2,4],"C":[1,2,5],"D":[1,2,6],"E":[1,3,4],"F":[1,3,5],"G":[1,3,6],"H":[1,4,5],"I":[1,4,6],"J":[1,5,6],"K":[2,3,4],"L":[2,3,5],"M":[2,3,6],"N":[2,4,5],"O":[2,4,6],"P":[2,5,6],"R":[3,4,5],"S":[3,4,6],"T":[3,5,6],"U":[4,5,6]}
NAMES={1:"LightGBM",2:"XGBoost",3:"CatBoost",4:"Random Forest",5:"Logistic Regression",6:"MLP"}
TEST_DAYS=365; TRAIN_DAYS=730; LEVERAGE=10; MARGIN_USD=1000; TP_MARGIN_PCT=0.20; SL_MARGIN_PCT=0.10; FEE=.0005; SLIPPAGE=.0002

def get_data():
    # OKX public historical candles; fetch backward in pages, no API key needed.
    rows=[]; start=int((time.time()-((TEST_DAYS+TRAIN_DAYS+250)*86400))*1000)
    after=None
    while True:
        params={"instId":"BTC-USDT","bar":"1D","limit":"300"}
        if after is not None: params["after"]=str(after)
        r=requests.get("https://www.okx.com/api/v5/market/history-candles",params=params,timeout=30); r.raise_for_status()
        payload=r.json()
        if payload.get("code")!="0": raise RuntimeError("OKX API error: "+str(payload))
        batch=payload.get("data",[])
        if not batch: break
        rows.extend(batch)
        oldest=min(int(z[0]) for z in batch)
        if oldest<=start or len(batch)<300: break
        after=oldest-1
        time.sleep(.15)
    rows=[z for z in rows if int(z[0])>=start]
    d=pd.DataFrame(rows,columns=["t","o","h","l","c","v","vol_ccy","vol_quote","confirm"])
    for z in ["o","h","l","c","v"]: d[z]=pd.to_numeric(d[z])
    d["date"]=pd.to_datetime(pd.to_numeric(d.t),unit="ms",utc=True)
    return d.drop_duplicates("date").set_index("date").sort_index()

def make_features(d):
    c=d.c; r=c.pct_change(); x=pd.DataFrame(index=d.index)
    for n in [1,2,3,5,7,14,21,30]:
        x[f"ret{n}"]=c.pct_change(n); x[f"vol{n}"]=r.rolling(n).std(); x[f"vchg{n}"]=d.v.pct_change(n)
    for n in [5,10,20,50,100,200]: x[f"ma{n}"]=c/c.rolling(n).mean()-1
    x["range"]=(d.h-d.l)/c; x["close_in_range"]=(c-d.l)/(d.h-d.l+1e-9)
    x["target"]=(c.shift(-1)>c).astype(int)
    return x.replace([np.inf,-np.inf],np.nan)

def make_model(i):
    if i==1: return LGBMClassifier(n_estimators=120,max_depth=5,learning_rate=.05,num_leaves=15,verbosity=-1)
    if i==2: return XGBClassifier(n_estimators=100,max_depth=3,learning_rate=.05,subsample=.85,colsample_bytree=.85,eval_metric="logloss",verbosity=0)
    if i==3: return CatBoostClassifier(iterations=100,depth=4,learning_rate=.05,verbose=False,allow_writing_files=False)
    if i==4: return RandomForestClassifier(n_estimators=150,max_depth=8,min_samples_leaf=5,n_jobs=-1,random_state=42,class_weight="balanced")
    if i==5: return make_pipeline(StandardScaler(),LogisticRegression(max_iter=400,class_weight="balanced"))
    return make_pipeline(StandardScaler(),MLPClassifier(hidden_layer_sizes=(32,16),max_iter=300,early_stopping=True,random_state=42))

def main():
    raw=get_data(); f=make_features(raw).dropna(); test_start=raw.index.max()-pd.Timedelta(days=TEST_DAYS)
    test_dates=list(f.index[f.index>=test_start]); votes={k:[] for k in COMBOS}; actual=[]; month=None; fitted={}
    for date in test_dates:
        ym=date.strftime("%Y-%m")
        if ym!=month:
            month=ym; train=f[(f.index<date)&(f.index>=date-pd.Timedelta(days=TRAIN_DAYS))]
            if len(train)<300: continue
            fitted={}
            for i in range(1,7):
                model=make_model(i); model.fit(train.drop(columns="target"),train.target); fitted[i]=model
        xx=f.loc[[date]].drop(columns="target"); pred={i:int(m.predict(xx)[0]) for i,m in fitted.items()}
        for k,ids in COMBOS.items():
            p=[pred[i] for i in ids]
            votes[k].append(1 if all(z==1 for z in p) else -1 if all(z==0 for z in p) else 0)
        actual.append(int(f.loc[date,"target"]))
    dates=test_dates[:len(actual)]; px=raw.loc[dates]; rows=[]
    for k,signals in votes.items():
        trades=[]; eq=peak=1.; dd=0.
        for j,s in enumerate(signals):
            if not s or j+1>=len(px): continue
            entry=px.iloc[j].c; exit=px.iloc[j+1].c
            raw_move=s*((exit-entry)/entry)
            # Close at TP/SL levels measured as PnL % of posted margin. 10x leverage means
            # TP 20% margin ~= +2% underlying; SL 10% margin ~= -1% underlying.
            tp_move=TP_MARGIN_PCT/LEVERAGE; sl_move=SL_MARGIN_PCT/LEVERAGE
            if raw_move>=tp_move: raw_move=tp_move
            elif raw_move<=-sl_move: raw_move=-sl_move
            ret=raw_move*LEVERAGE-2*(FEE+SLIPPAGE)*LEVERAGE
            trades.append(ret); eq*=max(.000001,1+ret); peak=max(peak,eq); dd=max(dd,(peak-eq)/peak)
        pos=[z for z in trades if z>0]; neg=[z for z in trades if z<=0]
        rows.append({"combo":k,"models":" + ".join(NAMES[i] for i in COMBOS[k]),"trades":len(trades),"no_trade_days":len(signals)-sum(bool(z) for z in signals),"win_rate_pct":round(100*len(pos)/len(trades),2) if trades else 0,"net_return_pct":round((eq-1)*100,2),"profit_factor":round(sum(pos)/abs(sum(neg)),3) if sum(neg) else None,"max_drawdown_pct":round(dd*100,2),"avg_trade_pct":round(np.mean(trades)*100,3) if trades else 0})
    out=Path("ml-backtest-results"); out.mkdir(exist_ok=True); res=pd.DataFrame(rows).sort_values("net_return_pct",ascending=False)
    res.to_csv(out/"combination_results.csv",index=False)
    with open(out/"summary.json","w") as fp: json.dump({"asset":"BTCUSDT","timeframe":"1d","test_period_days":TEST_DAYS,"training_lookback_days":TRAIN_DAYS,"monthly_walk_forward":True,"consensus":"all three models agree: LONG if all predict up, SHORT if all predict down, else NO TRADE","margin_per_entry_usd":MARGIN_USD,"leverage":LEVERAGE,"take_profit_pct_of_margin":TP_MARGIN_PCT*100,"stop_loss_pct_of_margin":SL_MARGIN_PCT*100,"fees_per_side_pct":FEE*100,"slippage_per_side_pct":SLIPPAGE*100,"results":rows},fp,indent=2)
    print(res.to_string(index=False))
if __name__=="__main__": main()
