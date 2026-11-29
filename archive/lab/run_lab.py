"""FyBud multi-agent discovery laboratory.

Live mode calls OpenAI Responses API. Dry-run mode makes ZERO API calls.
All 30 brand identities and operational details are fictional.
"""
from __future__ import annotations
import argparse
import csv
import json
import os
from pathlib import Path
import re
from datetime import datetime, timezone
from collections import defaultdict

from sim_engine import simulate_inventory

ROOT = Path(__file__).resolve().parent
KNOWN_FEATURES = [
    'SKU-level stockout RCA',
    'Automated reorder alerts',
    'Cross-channel inventory allocation',
    'Retail PO commercial validation',
    'Receiving appointment tracking',
    'Warehouse picking exception detection',
    'Expiry-aware replenishment',
    'Stock transfer delay monitoring',
    'OTIF service dashboard',
    'Supplier lead-time monitoring',
    'Demand variability alerts',
]
MODEL_RATES = {
    'gpt-6-luna': (0.10,0.50),
    'gpt-6.1-sol': (2.00,10.00),
    'gpt-6.1-terra': (1.00,5.00),
    'gpt-6-astra': (10.00,50.00),
}


def load_brands():
    return json.loads((ROOT/'brands.json').read_text(encoding='utf-8'))


def write_json(path:Path, obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')


def dump_event(path, event):
    with path.open('a',encoding='utf8') as f: f.write(json.dumps(event,ensure_ascii=False)+'\n')


def text_history(messages:list[dict], take=16):
    return '\n'.join(f"{m['speaker']}: {m['text']}" for m in messages[-take:])


def compress_backlog(backlog:dict):
    top=sorted(backlog.values(),key=lambda x:(-len(x['brand_ids']),x['feature']))[:9]
    return [{"feature":x['feature'],"brands_requesting":len(x['brand_ids']),
             "status":x['status']} for x in top]


def phrase_for(brand:dict):
    pain=brand['seeded_problem_family']
    mapping={
      'stock availability':'SKU-level stockout RCA',
      'allocation':'Cross-channel inventory allocation',
      'supplier delays':'Supplier lead-time monitoring',
      'appointments':'Receiving appointment tracking',
      'master-data validation':'Retail PO commercial validation',
      'picking':'Warehouse picking exception detection',
      'expiry planning':'Expiry-aware replenishment'
    }
    return mapping[pain]


def dry_brand_turn(brand, round_num, role, last_fybud):
    openings=[
        f"We're seeing {brand['primary_pain']} across {', '.join(brand['channels'])}. Why would we need a new tool?",
        f"Our constraint is {brand['constraint']}. How would you isolate which operational step causes the units to be lost?",
        f"I worry about: {brand['hidden_tradeoff']} What proof can you show before we adopt?",
        "Which transaction records do you need, and how will you separate fill rate from on-time delivery?",
        "Can we pilot the most relevant capability with just one warehouse or channel?",
        "What is the smallest success criterion, and will you track exceptions you cannot explain?",
    ]
    return openings[(round_num-1)%len(openings)]


def dry_fybud_turn(brand, round_num, shared_backlog):
    feature=phrase_for(brand)
    phrases=[
        f"I would first distinguish requested, allocated, picked, shipped and accepted units. Do you have those events available by SKU and channel?",
        f"Let's diagnose {feature.lower()} using timestamped evidence and separate eventual fill from delivery timeliness. Can you share a sample PO/order line?",
        f"I won't promise uplift yet. I'd propose a narrowly scoped pilot for {feature}, measuring unit shortfall, operational cost, and actual exceptions resolved.",
        f"We can map SKU IDs, PO lines, inventory balances, and receiving exceptions. If evidence is missing, the RCA should explicitly show 'unresolved'.",
        f"My revised product hypothesis is {feature}. We should test the same transactions before and after an intervention, without changing root-cause labels.",
        f"A decision gate could be: verify lower avoidable shortages without disproportionate stock growth. If not, we do not promote this to a product capability."
    ]
    return phrases[(round_num-1)%len(phrases)]


def dry_review(brand:dict, transcript:list[dict]):
    return {'customer_summary':f"{brand['name']} reports {brand['primary_pain']}; critical constraint: {brand['constraint']}.",
            'objections':[brand['hidden_tradeoff']],
            'success_metric':'Measured reduction in avoidable unfilled units with inventory/operational cost guardrails',
            'pilot_fit':'hypothesis only',
            'features':[{'feature':phrase_for(brand),'customer_evidence':brand['primary_pain'],
                         'test_plan':'Use timestamped PO/order/SKU-level evidence in a limited pilot'}]}


def live_call(client, *, model, instructions, input_text, max_output, meter, cap):
    if meter['usd'] >= cap:
        raise RuntimeError(f"Budget cap ${cap:.2f} reached. Stopping before another API call.")
    r=client.responses.create(model=model,instructions=instructions,input=input_text,
        reasoning={'effort':'low'},max_output_tokens=max_output,store=False)
    used_in=getattr(getattr(r,'usage',None),'input_tokens',0) or 0
    used_out=getattr(getattr(r,'usage',None),'output_tokens',0) or 0
    if model not in MODEL_RATES:
        raise ValueError(f"Unknown rates for {model}: add to MODEL_RATES before using")
    ir,orr=MODEL_RATES[model]
    # Conservative estimate treats all input as uncached. Does not price ancillary tools.
    estimate=(used_in*ir+used_out*orr)/1_000_000
    meter['usd']+=estimate
    meter['calls']+=1
    meter['tokens_in']+=used_in
    meter['tokens_out']+=used_out
    if not r.output_text.strip(): raise RuntimeError('Model returned empty output; raise max_output_tokens or lower reasoning effort')
    return r.output_text.strip()


def live_review(client, *, brand, transcript, model, meter, cap):
    from pydantic import BaseModel, Field
    class FeatureIdea(BaseModel):
        feature: str = Field(description='Choose EXACTLY one feature from the allowed list')
        customer_evidence: str
        test_plan: str
    class Review(BaseModel):
        customer_summary: str
        objections: list[str]
        success_metric: str
        pilot_fit: str
        features: list[FeatureIdea]
    if meter['usd']>=cap: raise RuntimeError('Budget cap reached before review')
    allowed=', '.join(KNOWN_FEATURES)
    response=client.responses.parse(
        model=model,store=False,reasoning={'effort':'low'},max_output_tokens=2400,
        instructions=("Act as the FyBud product research summarizer. Extract only things grounded in the transcript, "
                     "and separate hypotheses from evidence. Do NOT invent outcome metrics, promise uplift, or treat conversations as real research. "
                     f"Select 1-3 candidate features with names EXACTLY from: {allowed}. "
                     "No new name variants. An objection is a concern, not necessarily a refusal."),
        input=f"FICTIONAL COMPANY PROFILE: {brand['name']}, {brand['industry']}, {brand['country']}\n"
              f"DISCOVERY TRANSCRIPT:\n{text_history(transcript,24)}",
        text_format=Review)
    used_in=getattr(getattr(response,'usage',None),'input_tokens',0) or 0
    used_out=getattr(getattr(response,'usage',None),'output_tokens',0) or 0
    ir,orr=MODEL_RATES[model]
    meter['usd']+=(used_in*ir+used_out*orr)/1e6
    meter['calls']+=1; meter['tokens_in']+=used_in; meter['tokens_out']+=used_out
    result=response.output_parsed
    if result is None: raise RuntimeError('Structured review was not returned')
    return result.model_dump()


def run(args):
    brands=load_brands()
    if args.only:
        brands=[b for b in brands if b['id']==args.only.upper()]
        if not brands: raise SystemExit(f"Unknown brand {args.only}")
    else: brands=brands[:args.brands]
    if args.mode=='live':
        from dotenv import load_dotenv
        load_dotenv(ROOT/'.env')
        from openai import OpenAI
        key=os.environ.get('OPENAI_API_KEY','')
        if not key or key.startswith('replace_'):
            raise SystemExit('Set OPENAI_API_KEY in .env or environment before live mode')
        client=OpenAI(api_key=key,timeout=100,max_retries=2)
    else: client=None
    fybud_model=args.fybud_model or os.environ.get('FYBUD_MODEL','gpt-6.1-sol')
    brand_model=args.brand_model or os.environ.get('BRAND_MODEL','gpt-6-luna')
    # Defend budget estimate from silently using an unpriced model.
    if args.mode=='live' and (fybud_model not in MODEL_RATES or brand_model not in MODEL_RATES):
        raise SystemExit('Model needs a known price in MODEL_RATES before starting')
    timestamp=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    run_dir=(ROOT/'runs'/f'{timestamp}_{args.mode}_{len(brands)}brands')
    run_dir.mkdir(parents=True,exist_ok=True)
    (run_dir/'transcripts').mkdir(exist_ok=True)
    meter={'usd':0.0,'calls':0,'tokens_in':0,'tokens_out':0}
    backlog={}
    reviews=[]; simulations=[]
    config={'mode':args.mode,'rounds_per_brand':args.rounds,'brand_ids':[b['id'] for b in brands],
            'two_brand_roles':args.dual_brand_agents,'brand_model':brand_model,
            'fybud_model':fybud_model,'estimated_budget_usd':args.budget_usd,
            'created_utc':timestamp,'state':'running',
            'note':'All brands are fictional. Unverified product hypotheses are not measured improvements.'}
    write_json(run_dir/'experiment.json',config)
    def checkpoint():
        write_json(run_dir/'product_backlog.json',sorted(backlog.values(),key=lambda x:(-len(x['brand_ids']),x['feature'])))
        write_json(run_dir/'brand_reviews.json',reviews)
        write_json(run_dir/'usage.json',{**meter,'estimated_cost_usd':round(meter['usd'],5),
                                        'warning':'Estimates assume all input uncached; compare with API billing.'})
        write_json(run_dir/'inventory_results.json',simulations)
    try:
        for idx,brand in enumerate(brands,1):
            messages=[]
            shared=compress_backlog(backlog)
            print(f"\n[{idx}/{len(brands)}] {brand['name']} ({brand['country']} / {brand['industry']})")
            for round_num in range(1,args.rounds+1):
                role='Finance Lead' if args.dual_brand_agents and round_num%3==0 else 'Operations Lead'
                if args.mode=='dry-run':
                    brand_text=dry_brand_turn(brand,round_num,role,messages[-1]['text'] if messages else '')
                else:
                    instructions=(f"You are the {role} of {brand['name']}, a FICTIONAL {brand['industry']} company in {brand['country']}. "
                                  "You are an independent, skeptical buyer of FyBud inventory software, NOT an assistant to FyBud. "
                                  f"Your product channels: {', '.join(brand['channels'])}. "
                                  f"Main operational problem: {brand['primary_pain']}. Constraint: {brand['constraint']}. "
                                  f"Additional negotiation concern: {brand['hidden_tradeoff']}. "
                                  "Keep a consistent personality and facts. You can challenge costs, implementation, ROI, integrations, "
                                  "and data quality. Do not always agree. Ask one meaningful question or give one grounded objection. "
                                  "Speak naturally in 2-5 sentences. Do not claim actual interviews or outside research. "
                                  "This is a synthetic roleplay: don't invent certified results or other data not in this profile.")
                    brand_text=live_call(client,model=brand_model,instructions=instructions,
                        input_text=(f"Conversation round {round_num} of {args.rounds}. Stage: "
                                    f"{('discovery' if round_num<args.rounds/2 else 'pilot design')}.\n"
                                    f"Transcript:\n{text_history(messages)}\nReply in character as {role}."),
                        max_output=800,meter=meter,cap=args.budget_usd)
                brand_msg={'speaker':f"{brand['name']} — {role}",'text':brand_text,'round':round_num}
                messages.append(brand_msg)
                dump_event(run_dir/'events.jsonl',{'brand_id':brand['id'],**brand_msg})
                if args.mode=='dry-run':
                    fybud_text=dry_fybud_turn(brand,round_num,shared)
                else:
                    instructions=("You are FyBud's product founder / solutions architect. Your goal is to discover actual needs before proposing a solution. "
                        "Do not force-fit inventory software; explicitly separate symptoms (fill rate, OTIF) from causal evidence. "
                        "Ask targeted questions, acknowledge trade-offs, challenge unsupported assumptions, and offer minimal testable pilots. "
                        "You can propose a product feature, but cannot fabricate a completed feature, integration, or numeric improvement. "
                        "Avoid customer flattery and sales clichés. Keep each message natural and concise (2-6 sentences). "
                        "This is a synthetic customer simulation, not real customer validation.\n"
                        f"Cross-customer feature hypotheses (not proof): {json.dumps(shared,ensure_ascii=False)}")
                    fybud_text=live_call(client,model=fybud_model,instructions=instructions,
                        input_text=(f"Current customer: {brand['name']} ({brand['industry']}, {brand['country']}). "
                                    f"Conversation round {round_num} of {args.rounds}.\n"
                                    f"Transcript:\n{text_history(messages)}\nRespond to customer's latest statement."),
                        max_output=1000,meter=meter,cap=args.budget_usd)
                fy_msg={'speaker':'FyBud','text':fybud_text,'round':round_num}
                messages.append(fy_msg)
                dump_event(run_dir/'events.jsonl',{'brand_id':brand['id'],**fy_msg})
                print(f"  Round {round_num}: {role} ↔ FyBud")
            # Review the exchange, not a preselected answer key.
            if args.mode=='dry-run': review=dry_review(brand,messages)
            else: review=live_review(client,brand=brand,transcript=messages,
                                    model=fybud_model,meter=meter,cap=args.budget_usd)
            review['brand_id']=brand['id']; review['brand_name']=brand['name']
            reviews.append(review)
            for item in review['features']:
                feature=item['feature']
                # Product backlog uses a controlled vocabulary, so counts aggregate.
                if feature not in KNOWN_FEATURES: continue
                if feature not in backlog:
                    backlog[feature]={'feature':feature,'brand_ids':[], 'first_seen_brand':brand['id'],
                                     'status':'hypothesis', 'evidence':[]}
                b=backlog[feature]
                if brand['id'] not in b['brand_ids']: b['brand_ids'].append(brand['id'])
                b['evidence'].append({'brand_id':brand['id'],'quote_or_summary':item['customer_evidence'][:400]})
                # This is a discovery priority, NOT an implemented product.
                if len(b['brand_ids'])>=3: b['status']='priority candidate — requires implementation & testing'
            sim=simulate_inventory(brand,seed=args.seed)
            simulations.append(sim)
            transcript_md=f"# {brand['name']} — Fictional discovery session\n\n"
            transcript_md+=f"Region: {brand['country']} | Industry: {brand['industry']}\n\n"
            for m in messages: transcript_md+=f"### Round {m['round']} — {m['speaker']}\n\n{m['text']}\n\n"
            transcript_md+=f"## Product research review (hypotheses)\n\n{json.dumps(review,indent=2,ensure_ascii=False)}\n"
            (run_dir/'transcripts'/f"{brand['id']}_{brand['name']}.md").write_text(transcript_md,encoding='utf8')
            write_json(run_dir/'product_versions'/f'after_{brand["id"]}.json',
                       {'after_customer':brand['name'],'backlog':compress_backlog(backlog)})
            checkpoint()
        config['state']='completed'
    except (KeyboardInterrupt, Exception) as exc:
        config['state']='interrupted'; config['error']=str(exc)
        write_json(run_dir/'experiment.json',config)
        checkpoint()
        if isinstance(exc,KeyboardInterrupt): print('\nInterrupted. Partial run files saved.')
        else: raise
    else:
        write_json(run_dir/'experiment.json',config)
        with (run_dir/'inventory_results.csv').open('w',newline='',encoding='utf8') as f:
            writer=csv.DictWriter(f,fieldnames=list(simulations[0]) if simulations else [])
            if simulations: writer.writeheader(); writer.writerows(simulations)
        avg_base=sum(s['baseline_fill_pct'] for s in simulations)/len(simulations) if simulations else 0
        avg_new=sum(s['proposed_fill_pct'] for s in simulations)/len(simulations) if simulations else 0
        report=f"# FyBud experiment report — {args.mode}\n\n"
        report+=f"Brands: {len(reviews)} | Rounds/brand: {args.rounds} | Models: {brand_model} / {fybud_model}\n\n"
        report+=f"Estimated API spend (uncached conservative approximation): ${meter['usd']:.4f}\n\n"
        report+=f"## Toy replenishment experiment (independent of conversations)\n\n"
        report+=f"Unweighted average baseline fill: {avg_base:.2f}% | Daily-review fill: {avg_new:.2f}%.\n\n"
        report+="**Not evidence of actual FyBud product improvement.** This test changes one reorder policy on synthetic demand only. It does NOT simulate OTIF, appointments, true multi-echelon allocation, financial profit, or validate the ideas raised by the agents.\n\n"
        report+='## Cross-customer candidate capabilities\n\n'
        for b in sorted(backlog.values(),key=lambda v:-len(v['brand_ids'])):
            report+=f"- {b['feature']}: requested/proposed in {len(b['brand_ids'])} brand sessions; {b['status']}\n"
        (run_dir/'report.md').write_text(report,encoding='utf8')
        checkpoint()
        print(f"\nDONE: {run_dir}\nAPI calls: {meter['calls']} | Estimated USD: ${meter['usd']:.4f}")
        print(f"Toy refill simulation mean fill: {avg_base:.2f}% → {avg_new:.2f}% (not real-world results)")
    return run_dir

if __name__=='__main__':
    p=argparse.ArgumentParser(description='FyBud 30-brand multi-agent discovery laboratory')
    p.add_argument('--mode',choices=['dry-run','live'],default='dry-run')
    p.add_argument('--brands',type=int,default=3,help='First N of 30 brands')
    p.add_argument('--only',help='Run a single brand by ID e.g. B01')
    p.add_argument('--rounds',type=int,default=6,help='Each round = customer turn + FyBud reply')
    p.add_argument('--dual-brand-agents',action='store_true',help='Alternate operations and finance roles')
    p.add_argument('--budget-usd',type=float,default=10.0,help='Conservative estimated usage soft cap; not a platform hard limit')
    p.add_argument('--fybud-model',default=None)
    p.add_argument('--brand-model',default=None)
    p.add_argument('--seed',type=int,default=42)
    a=p.parse_args()
    if not 1<=a.brands<=30: p.error('--brands must be 1..30')
    if not 2<=a.rounds<=30: p.error('--rounds must be 2..30')
    if a.budget_usd<=0: p.error('--budget-usd must be positive')
    run(a)
