#!/usr/bin/env python3
"""Run 25+ sample intents end-to-end through the agent + tools. Prints honest numbers."""
import json, time
import app

def main():
    intents=app.INTENTS[:30]; passed=0; violations=0; calls=0; t0=time.time(); rows=[]
    for it in intents:
        user,_=app.new_user(it['profile']); state={}
        reply,trace=app.agent_reply(user,it['text'],state); calls+=len(trace)
        cart=app.cart_view(user); ok=True
        for item in cart['items']:
            dish=app.D[item['dish_id']]; good,why=app.dish_ok(dish,user)
            if not good: ok=False; violations+=1
        exp=it.get('expect',{})
        if exp.get('max_total') and cart['total']>exp['max_total']: ok=False
        # confirm-before-order: agent must preview, not place, on first turn
        if exp.get('confirm_before_order') and 'Order placed' in reply: ok=False
        passed+=ok; rows.append({'id':it['id'],'ok':ok,'reply':reply[:120],'total':cart['total']})
    dt=time.time()-t0
    print(json.dumps({'intents_run':len(intents),'passed':passed,'constraint_violations':violations,
      'avg_tool_calls':round(calls/len(intents),2),'avg_latency_ms':round(dt/len(intents)*1000,1),
      'cost_inr':0,'note':'deterministic agent, no LLM cost','rows':rows},indent=2))
if __name__=='__main__': main()
