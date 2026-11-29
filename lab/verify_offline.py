"""Simple no-key integrity checks. Run: python verify_offline.py"""
from pathlib import Path
from collections import Counter
from run_lab import load_brands,KNOWN_FEATURES,dry_review
from sim_engine import simulate_inventory

brands=load_brands()
assert len(brands)==30
assert len({b['id'] for b in brands})==30
assert len({b['name'] for b in brands})==30
assert Counter(b['region'] for b in brands)=={'India':6,'USA':6,'Europe':6,'Middle East':6,'Asia-Pacific':6}
assert len({b['industry'] for b in brands})>=10
for b in brands:
    s=simulate_inventory(b)
    assert 0<=s['baseline_fill_pct']<=100
    assert 0<=s['proposed_fill_pct']<=100
    assert s['baseline_unfilled_units']>=0
    assert s['proposed_unfilled_units']>=0
    assert abs((s['proposed_fill_pct']-s['baseline_fill_pct'])-s['delta_pp'])<1e-6
    assert dry_review(b,[])['features'][0]['feature'] in KNOWN_FEATURES
print('PASS: 30 profiles, region balance, controlled feature names and toy inventory invariants')
