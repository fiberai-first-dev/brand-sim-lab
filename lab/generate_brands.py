"""Create 30 fictional brands with deliberately varied operating conditions."""
from pathlib import Path
import json

BRANDS = [
# region, country, name, industry, pain, constraint, channels
('India','India','MasalaTrail','Snacking','bestseller stockouts across quick commerce','limited expiry window','Shopify, Blinkit, Zepto'),
('India','India','GlowSutra','Beauty & personal care','variant-level replenishment errors','high launch and promotional volatility','Shopify, Nykaa, Amazon'),
('India','India','LoomLane','Apparel','size-colour inventory fragmentation','frequent season changes','Shopify, Myntra, retail'),
('India','India','NourishNest','Supplements','replenishment and batch-availability gaps','batch traceability and expiry','Shopify, Amazon, pharmacies'),
('India','India','PawBowl','Pet care','repeat-demand stockouts','limited working capital','Shopify, Amazon, retail'),
('India','India','UrbanBasket','Multi-category retail','store-versus-online inventory mismatch','legacy POS reconciliation','Website, physical stores, marketplaces'),
('USA','United States','SnackHarbor','Snacking','retailer PO fill-rate declines','case-pack multiples and shelf-life requirements','Shopify, Walmart, Amazon'),
('USA','United States','RadiantForge','Beauty & personal care','promotional demand spikes','high customer acquisition costs','Shopify, Amazon, retail'),
('USA','United States','FitRidge','Sports & outdoors','seasonal demand and stock fragmentation','oversized products','Shopify, Amazon, specialty retail'),
('USA','United States','HomeSprig','Home & living','supplier lead-time variability','bulky inventory','Shopify, retail'),
('USA','United States','LittleComet','Baby & parenting','service failures on fast-moving essentials','strict product availability expectations','Shopify, Target, Amazon'),
('USA','United States','CircuitBloom','Consumer electronics','sku proliferation and overstock/stockout mix','fast obsolescence','Shopify, Amazon, Best Buy'),
('Europe','Germany','NordLeaf','Personal care','warehouse allocation imbalance','cross-border packaging labels','Shopify, Amazon EU, retail'),
('Europe','France','BelleMosaic','Beauty & personal care','launch-driven inventory swings','SKU-specific regulatory claims','Shopify, Sephora, retail'),
('Europe','United Kingdom','BiscuitVale','Snacking','short shelf-life write-offs','strict distributor appointments','Shopify, grocery retail'),
('Europe','Netherlands','VeloraWear','Apparel','style-size out-of-stock frequency','multi-country returns','Shopify, Zalando'),
('Europe','Spain','CasaRia','Home & living','long supplier replenishment lead times','cross-border freight','Shopify, marketplaces'),
('Europe','Sweden','PawNord','Pet care','subscriptions competing with retail replenishment','high service commitment','Shopify, marketplaces, pet shops'),
('Middle East','UAE','DesertBite','Snacking','warehouse-to-marketplace PO delays','import lead-time uncertainty','Shopify, Noon, grocery'),
('Middle East','Saudi Arabia','OasisGlow','Beauty & personal care','high-demand SKU shortages','campaign surges','Shopify, Amazon.sa, retail'),
('Middle East','UAE','MajlisLiving','Home & living','demand spikes and slow-moving stock','large order-size variability','Shopify, retail'),
('Middle East','Saudi Arabia','SwiftAbaya','Fashion','size/colour imbalances','festival-season peaks','Shopify, marketplaces'),
('Middle East','Qatar','PalmPaws','Pet care','distributor and storefront stock mismatch','imports and customs timing','Shopify, pet retail'),
('Middle East','UAE','MiniOasis','Baby & parenting','fast replenishment of essentials','premium-delivery promises','Shopify, marketplaces'),
('Asia-Pacific','Singapore','HarborCrave','Snacking','multi-channel short shipments','tight warehouse capacity','Shopify, supermarkets, marketplaces'),
('Asia-Pacific','Japan','KireiForm','Beauty & personal care','high SKU complexity','tight product quality standards','Website, Rakuten, retail'),
('Asia-Pacific','Australia','SouthernPaw','Pet care','subscription demand forecasting','long distances between fulfilment centres','Shopify, retail'),
('Asia-Pacific','Indonesia','KainWorks','Apparel','marketplace versus D2C stock splitting','flash-sale spikes','Shopify, Tokopedia, Shopee'),
('Asia-Pacific','South Korea','SeoulPulse','Consumer electronics','launch inventory imbalance','rapid product refresh','Website, Coupang, retail'),
('Asia-Pacific','Malaysia','PurePantry','Health foods','expiry and replenishment inefficiencies','small suppliers and fixed production runs','Shopify, grocery, marketplaces'),
]

def generate():
    industries = sorted(set(x[3] for x in BRANDS))
    pains = ['stock availability','allocation','supplier delays','appointments','master-data validation','picking','expiry planning']
    out=[]
    for i,(reg,country,name,industry,pain,constraint,channels) in enumerate(BRANDS,1):
        out.append({
            'id':f'B{i:02d}','name':name,'fictional':True,'region':reg,'country':country,
            'industry':industry,'channels':[x.strip() for x in channels.split(',')],
            'primary_pain':pain,'constraint':constraint,
            'operations_lead':f'{name} Head of Operations',
            'finance_lead':f'{name} Commercial/Finance Lead',
            'lead_time_days':3+(i%7),'replenishment_cycle_days':5+(i%5),
            'demand_volatility':round(0.16+(i%6)*0.07,2),
            'hidden_tradeoff':('Cash is tight: reject solutions requiring a large inventory build.' if i%3==0 else
                                'Cannot accept major disruption to current ERP/WMS integrations.' if i%3==1 else
                                'Needs measurable value within 90 days, not just dashboard visuals.'),
            'customer_maturity':['early-growth','growth','omnichannel-scaling'][i%3],
            'seeded_problem_family':pains[(i-1)%len(pains)]
        })
    path=Path(__file__).with_name('brands.json')
    path.write_text(json.dumps(out,indent=2,ensure_ascii=False),encoding='utf8')
    print(f'Wrote {len(out)} fictional brands in {len(set(x["region"] for x in out))} regions across {len(industries)} product sectors')

if __name__=='__main__': generate()
