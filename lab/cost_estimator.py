"""USD estimate using OpenAI Standard 2026 rates; check current API pricing first."""
import argparse
PRICES={'gpt-6-luna':(0.10,0.50),'gpt-6.1-terra':(1.,5.),
        'gpt-6.1-sol':(2.,10.),'gpt-6-astra':(10.,50.)}

def cost(model,n,input_tokens,output_tokens):
    i,o=PRICES[model]
    return n*(input_tokens*i+output_tokens*o)/1_000_000

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--brands',type=int,default=30)
    p.add_argument('--rounds',type=int,default=8)
    p.add_argument('--input',type=int,default=5000)
    p.add_argument('--output',type=int,default=800)
    p.add_argument('--brand-model',choices=PRICES.keys(),default='gpt-6-luna')
    p.add_argument('--fybud-model',choices=PRICES.keys(),default='gpt-6.1-sol')
    a=p.parse_args()
    nc=a.brands*a.rounds
    b=cost(a.brand_model,nc,a.input,a.output)
    f=cost(a.fybud_model,nc,a.input,a.output)
    summary=cost(a.fybud_model,a.brands,8000,1200)
    print(f'{nc} brand responses + {nc} FyBud responses + {a.brands} review outputs = {nc*2+a.brands} API calls')
    print(f'Brand-agent estimate: ${b:.2f}; FyBud dialogue: ${f:.2f}; reviews: ${summary:.2f}')
    print(f'Total estimate: ${b+f+summary:.2f} (before retries, extra judging, tools, hidden reasoning tokens, taxes or other provider charges)')
