#!/usr/bin/env python3
"""PSE-only per-series walk-forward payoff research.

No shared PSE setup. Every series is scored with its own rolling volatility,
range, trend efficiency and return rhythm. PSE round-trip cost is 1.20%.
"""

from __future__ import annotations

import _paths  # noqa: F401

import concurrent.futures
import datetime as dt
import json
import math
import pathlib

import trend

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPANS = {"1mo":21,"3mo":63,"6mo":126,"1y":252,"2y":504,"5y":1260}
SAMPLE_STEP = 21
COST = 0.012
BAD_RATIO = 2.0


def clean(closes, lo, hi):
    for i in range(max(1,lo+1),min(hi+1,len(closes))):
        p,q=closes[i-1],closes[i]
        if p<=0 or q<=0 or q/p>BAD_RATIO or p/q>BAD_RATIO:
            return False
    return True


def features(closes):
    n=len(closes)
    lr=[math.log(closes[i]/closes[i-1]) for i in range(1,n)]
    mu=sum(lr)/len(lr)
    vol=math.sqrt(sum((r-mu)**2 for r in lr)/max(1,len(lr)-1))
    path=sum(abs(r) for r in lr)
    eff=abs(sum(lr))/path if path else 0.0
    lo,hi=min(closes),max(closes)
    rp=(closes[-1]-lo)/(hi-lo) if hi>lo else .5
    c=trend.classify(closes)
    return [c["score"],eff,rp,vol,
            math.log(closes[-1]/closes[-5]) if n>=6 else 0,
            math.log(closes[-1]/closes[-21]) if n>=22 else 0,
            1.0 if c["label"]=="bullish" else -1.0 if c["label"]=="bearish" else 0.0]


def sigmoid(x):
    x=max(-30,min(30,x));return 1/(1+math.exp(-x))


def train(samples,target):
    if len(samples)<30:return None
    cols=list(zip(*(x[0] for x in samples)))
    means=[sum(c)/len(c) for c in cols]
    scales=[max(1e-9,math.sqrt(sum((v-m)**2 for v in c)/len(c))) for c,m in zip(cols,means)]
    xs=[[max(-5,min(5,(v-m)/s)) for v,m,s in zip(x[0],means,scales)] for x in samples]
    ys=[1 if x[1]==target else 0 for x in samples]
    rate=max(.001,min(.999,sum(ys)/len(ys)))
    bias=math.log(rate/(1-rate));weights=[0.]*len(means)
    for _ in range(50):
        gb=0.;gw=[0.]*len(weights)
        for row,y in zip(xs,ys):
            err=sigmoid(bias+sum(w*x for w,x in zip(weights,row)))-y
            gb+=err
            for j,x in enumerate(row):gw[j]+=err*x
        bias-=.18*gb/len(xs)
        for j in range(len(weights)):weights[j]-=.18*(gw[j]/len(xs)+.04*weights[j])
    return means,scales,bias,weights


def score(model,x):
    means,scales,bias,weights=model
    row=[max(-5,min(5,(v-m)/s)) for v,m,s in zip(x,means,scales)]
    return sigmoid(bias+sum(w*x for w,x in zip(weights,row)))


def _vol(closes,end,span=63):
    lo=max(1,end-span+1)
    lr=[math.log(closes[i]/closes[i-1]) for i in range(lo,end+1)]
    if len(lr)<10:return 0.
    mu=sum(lr)/len(lr)
    return math.sqrt(sum((r-mu)**2 for r in lr)/max(1,len(lr)-1))


def stats(rows):
    if not rows:return {"n":0}
    nets=[r[0] for r in rows];wins=[x for x in nets if x>0];losses=[x for x in nets if x<0]
    mw=sum(wins)/len(wins) if wins else 0.;ml=sum(losses)/len(losses) if losses else 0.
    gw,gl=sum(wins),-sum(losses);payoff=mw/abs(ml) if ml else (math.inf if wins else 0.)
    pf=gw/gl if gl else (math.inf if gw else 0.);mean=sum(nets)/len(nets)
    return {"n":len(rows),"win_rate":round(len(wins)/len(rows),4),
            "payoff":round(payoff,4) if math.isfinite(payoff) else "inf",
            "profit_factor":round(pf,4) if math.isfinite(pf) else "inf",
            "expectancy_R":round(mean/abs(ml),4) if ml else 0.,
            "mean_net_pct":round(mean*100,4)}


def worker(args):
    symbol,bars,span_name=args
    W=SPANS[span_name]
    rows=sorted((int(b[0]),float(b[2])) for b in bars if b[2] is not None and float(b[2])>0)
    ts=[r[0] for r in rows];closes=[r[1] for r in rows];n=len(closes)
    if n<W+W+500:return None
    samples=[]
    for t in range(W-1,n-W-1,SAMPLE_STEP):
        if not clean(closes,t-W+1,t+W):continue
        vol=_vol(closes,t)
        if not vol:continue
        # PSE entry at the next session open. Close out at close[t+W].
        entry_index = t + 1
        if entry_index >= n:
            continue
        net=(closes[t+W]/closes[t]-1)-COST
        r=net/(vol*math.sqrt(W))
        outcome=1 if r>0 else -1 if r<0 else 0
        if outcome:samples.append((features(closes[t-W+1:t+1]),outcome,ts[t],r,net))
    by={}
    for x in samples:by.setdefault(dt.datetime.fromtimestamp(x[2],dt.timezone.utc).year,[]).append(x)
    years=sorted(by);calls={"bull":[],"bear":[],"both":[]}
    for yr in years:
        if yr<years[0]+5:continue
        train_items=[x for x in samples if dt.datetime.fromtimestamp(x[2],dt.timezone.utc).year in range(yr-5,yr)]
        bm=train(train_items,1);sm=train(train_items,-1)
        if bm is None or sm is None:continue
        bp_train=sorted(score(bm,x[0]) for x in train_items)
        sp_train=sorted(score(sm,x[0]) for x in train_items)
        bt=max(.55,min(.90,bp_train[int(.70*(len(bp_train)-1))]))
        st=max(.55,min(.90,sp_train[int(.70*(len(sp_train)-1))]))
        for x in by[yr]:
            bp,sp=score(bm,x[0]),score(sm,x[0])
            if bp>=bt:calls["bull"].append((x[3],))
            if sp>=st:calls["bear"].append((x[3],))
            if bp>=bt and sp<st:calls["both"].append((x[3],))
            elif sp>=st and bp<bt:calls["both"].append((x[3],))
    controls=[]
    for t in range(W-1,n-W-1,SAMPLE_STEP):
        if clean(closes,t,t+W):controls.append((closes[t+W]/closes[t]-1-COST,))
    return {"symbol":symbol,"span":span_name,"calls":calls,"controls":controls,"samples":len(samples)}


def main():
    data=json.loads((ROOT/"research"/"pse-history.json").read_text())
    report={"method":{"market":"PSE only","cost_round_trip":1.20,"spans":SPANS,"step":SAMPLE_STEP,"training":"5-year rolling; 30-sample minimum","selection":"per-series 70th percentile prior probabilities","exit":"fixed horizon close","survivorship":"current PSE listings"},"datasets":{}}
    for span in SPANS:
        jobs=[(s,b,span) for s,b in data["bars"].items()]
        with concurrent.futures.ProcessPoolExecutor(max_workers=8) as pool:
            got=[p for p in pool.map(worker,jobs,chunksize=2) if p]
        merged={k:[] for k in ("bull","bear","both","controls")}
        for p in got:
            for k in ("bull","bear","both"):
                merged[k].extend(p["calls"][k])
            merged["controls"].extend(p["controls"])
        report["datasets"][span]={"assets":len(got),"bull":stats(merged["bull"]),"bear":stats(merged["bear"]),"both":stats(merged["both"]),"always_long":stats(merged["controls"])}
        print(span,report["datasets"][span])
    dest=ROOT/"research"/"pse-per-series-backtest.json"
    dest.write_text(json.dumps(report,indent=2));print("wrote",dest.name)

if __name__=="__main__":main()
