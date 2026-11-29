"""Deterministic toy inventory experiment; NOT proof of real-world uplift.

Compares periodic (baseline) and daily (proposed) reorder reviews on exactly
matching synthetic 90-day demand. Does not attempt full OTIF / trade-PO RCA.
"""
import random


def simulate_inventory(brand: dict, days: int = 90, seed: int = 42) -> dict:
    rng = random.Random(seed + int(brand['id'][1:]) * 101)
    lead = int(brand['lead_time_days'])
    cycle = int(brand['replenishment_cycle_days'])
    vol = float(brand['demand_volatility'])
    traces = []
    for sku in range(4):
        for channel in ('owned', 'partner'):
            mean = 9 + (sku*4) + (3 if channel=='partner' else 0)
            demands=[]
            for d in range(days):
                promotion = 1.75 if d in range(29,36) or d in range(64,69) else 1
                dmd=max(0,round(rng.gauss(mean*promotion, mean*vol)))
                demands.append(dmd)
            inventory=max(2,round(mean * (lead + (2 if sku % 2 else 3))))
            traces.append((mean, demands, inventory))

    def replay(policy: str):
        ordered=fulfilled=stock_sum=stock_days=po_count=0
        for mean, demands, start_stock in traces:
            inventory=start_stock
            arrivals={}
            for d, demand in enumerate(demands):
                inventory+=arrivals.get(d,0)
                review = policy=='daily' or d % cycle == 0
                if review:
                    in_transit=sum(qty for when,qty in arrivals.items() if when>d)
                    # The pilot feature: daily visibility and smaller, frequent reorders.
                    # Note: stock cover differs by policy; inventory cost tradeoff matters.
                    cover = 4 if policy=='daily' else (cycle + 2)
                    target=round(mean * (lead + cover))
                    new_order=max(0, target - inventory - in_transit)
                    if new_order>0 and d+lead<days:
                        arrivals[d+lead]=arrivals.get(d+lead,0)+new_order
                        po_count+=1
                filled=min(inventory,demand)
                inventory-=filled
                ordered+=demand
                fulfilled+=filled
                stock_sum+=inventory
                stock_days+=1
        return {'demand_units':ordered,'fulfilled_units':fulfilled,
                'fill_rate_pct':round(100*fulfilled/ordered,2),
                'unfilled_units':ordered-fulfilled,'avg_units_on_hand':round(stock_sum/stock_days,1),
                'purchase_orders':po_count}
    base=replay('periodic')
    proposed=replay('daily')
    return {'brand_id':brand['id'],'brand':brand['name'],
            'experiment':'Reorder review frequency: periodic vs daily',
            'scope':'Synthetic unit fill rate only; no OTIF or profit estimate',
            'baseline_fill_pct':base['fill_rate_pct'],
            'proposed_fill_pct':proposed['fill_rate_pct'],
            'delta_pp':round(proposed['fill_rate_pct']-base['fill_rate_pct'],2),
            'baseline_unfilled_units':base['unfilled_units'],
            'proposed_unfilled_units':proposed['unfilled_units'],
            'baseline_avg_stock':base['avg_units_on_hand'],
            'proposed_avg_stock':proposed['avg_units_on_hand'],
            'baseline_purchase_orders':base['purchase_orders'],
            'proposed_purchase_orders':proposed['purchase_orders'],
            'total_demand_units':base['demand_units']}
