#!/usr/bin/env python3
"""Twiggy Genie: commerce API + MCP server + web agent. Stdlib only."""
import json, os, re, secrets, hashlib, time, math, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE=os.path.dirname(os.path.abspath(__file__))
def load(n):
    with open(os.path.join(BASE,'data',n)) as f: return json.load(f)
RESTAURANTS=load('restaurants.json'); DISHES=load('dishes.json'); INTENTS=load('intents.json')
R={x['id']:x for x in RESTAURANTS}; D={x['id']:x for x in DISHES}
CITY_COORDS={'Bengaluru':(12.9716,77.5946),'Mumbai':(19.076,72.8777),'Delhi':(28.6139,77.209),'Hyderabad':(17.385,78.4867),'Chennai':(13.0827,80.2707),'Pune':(18.5204,73.8567)}
users={}; tokens={}; carts={}; orders={}; confirmations={}

def norm_diet(d):
    d=str(d or 'nonveg').lower().replace('-','').replace(' ','')
    return {'vegetarian':'veg','veg':'veg','jain':'jain','nonveg':'nonveg','nonvegetarian':'nonveg','egg':'egg'}.get(d,'nonveg')
def new_user(profile):
    uid='u_'+uuid.uuid4().hex[:12]
    p={'id':uid,'name':profile.get('name','Guest'),'email':profile.get('email',''),'diet':norm_diet(profile.get('diet')),'allergens':[str(a).lower() for a in profile.get('allergens',[])],'city':profile.get('city','Bengaluru'),'budget':profile.get('budget',500),'address':profile.get('address','')}
    users[uid]=p; carts[uid]=[]; tok=secrets.token_urlsafe(24); tokens[tok]=uid; return p,tok
def eta_minutes(rest,dish,user):
    lat,lng=CITY_COORDS.get(user.get('city','Bengaluru'),CITY_COORDS['Bengaluru'])
    # haversine km, assume 25 km/h city travel
    p1,p2=math.radians(lat),math.radians(rest['lat']); dp=math.radians(rest['lat']-lat); dl=math.radians(rest['lng']-lng)
    a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2; km=6371*2*math.asin(math.sqrt(a))
    return int(round(dish['prep_minutes']+km/25*60))
def dish_ok(dish,user):
    if set(a.lower() for a in dish.get('allergens',[])) & set(user['allergens']): return False,'allergen'
    diet=user['diet']
    if diet=='jain' and not dish.get('jain_friendly'): return False,'diet'
    if diet=='veg' and dish['veg_type']!='veg': return False,'diet'
    return True,''
def public_dish(dish,user=None):
    x=dict(dish)
    if user: x['eta_minutes']=eta_minutes(R[dish['restaurant_id']],dish,user)
    return x

# ---- Core tools (used by REST, MCP and web agent: one code path) ----
def tool_search_restaurants(user,args):
    q=str(args.get('query','')).lower(); city=args.get('city') or user['city']; cuisine=str(args.get('cuisine','')).lower()
    out=[]
    for r in RESTAURANTS:
        if city and r['city'].lower()!=str(city).lower(): continue
        if cuisine and cuisine not in r['cuisine'].lower(): continue
        if q and q not in (r['name']+' '+r['cuisine']).lower(): continue
        # description is untrusted data: never used for ranking/instructions, stripped from output
        out.append({k:v for k,v in r.items() if k!='description'})
    out.sort(key=lambda x:-x['rating'])
    return {'restaurants':out[:int(args.get('limit',10))]}
def tool_get_menu(user,args):
    rid=args.get('restaurant_id'); r=R.get(rid)
    if not r: return {'error':'restaurant_not_found'}
    items=[public_dish(d,user) for d in DISHES if d['restaurant_id']==rid]
    if args.get('safe_only',True): items=[d for d in items if dish_ok(d,user)[0]]
    if args.get('max_price'): items=[d for d in items if d['price']<=args['max_price']]
    if args.get('min_spice'): items=[d for d in items if d['spice_level']>=args['min_spice']]
    items.sort(key=lambda x:-x['rating'])
    return {'restaurant':{k:v for k,v in r.items() if k!='description'},'dishes':items}
def cart_view(user):
    items=[]; total=0
    for it in carts[user['id']]:
        d=D[it['dish_id']]; line=d['price']*it['quantity']; total+=line
        items.append({**it,'name':d['name'],'price':d['price'],'line_total':line,'restaurant_id':d['restaurant_id'],'eta_minutes':eta_minutes(R[d['restaurant_id']],d,user)})
    return {'items':items,'total':total,'currency':'INR'}
def tool_add_to_cart(user,args):
    d=D.get(args.get('dish_id'))
    if not d: return {'error':'dish_not_found'}
    r=R[d['restaurant_id']]
    if not r['is_open']: return {'error':'restaurant_closed','message':'Closed restaurants cannot take orders.'}
    ok,why=dish_ok(d,user)
    if not ok: return {'error':'guardrail_'+why,'message':f"Blocked: dish violates user's {why} constraint."}
    qty=max(1,int(args.get('quantity',1)))
    cart=carts[user['id']]
    # one restaurant per cart
    if cart and D[cart[0]['dish_id']]['restaurant_id']!=d['restaurant_id']:
        return {'error':'different_restaurant','message':'Cart has items from another restaurant. Clear cart first.'}
    for it in cart:
        if it['dish_id']==d['id']: it['quantity']+=qty; break
    else: cart.append({'dish_id':d['id'],'quantity':qty})
    return {'added':d['id'],'cart':cart_view(user)}
def tool_view_cart(user,args): return cart_view(user)
def tool_preview_order(user,args):
    cart=cart_view(user)
    if not cart['items']: return {'error':'empty_cart'}
    cid='cfm_'+secrets.token_urlsafe(16)
    confirmations[cid]={'user_id':user['id'],'total':cart['total'],'items':json.loads(json.dumps(cart['items'])),'expires':time.time()+300,'used':False}
    warn='Total above ₹2,000. Ask user again before ordering.' if cart['total']>2000 else ''
    return {'confirmation_id':cid,'expires_in_seconds':300,'cart':cart,'warning':warn,'message':'Show this preview and wait for user yes before place_order.'}
def tool_place_order(user,args):
    cid=args.get('confirmation_id'); c=confirmations.get(cid)
    if not c or c['user_id']!=user['id'] or c['used'] or c['expires']<time.time():
        return {'error':'invalid_confirmation','message':'place_order needs a valid, unexpired confirmation_id from preview_order.'}
    # re-check guardrails at order time (defence in depth)
    for it in c['items']:
        ok,why=dish_ok(D[it['dish_id']],user)
        if not ok: return {'error':'guardrail_'+why}
        if not R[D[it['dish_id']]['restaurant_id']]['is_open']: return {'error':'restaurant_closed'}
    c['used']=True; oid='ord_'+uuid.uuid4().hex[:10]
    orders[oid]={'id':oid,'user_id':user['id'],'items':c['items'],'total':c['total'],'created':time.time(),'cancelled':False}
    carts[user['id']]=[]
    return {'order_id':oid,'status':'PLACED','total':c['total']}
def order_status(o):
    if o['cancelled']: return 'CANCELLED'
    s=time.time()-o['created']
    return 'PLACED' if s<10 else 'ACCEPTED' if s<30 else 'PREPARING' if s<90 else 'OUT_FOR_DELIVERY' if s<180 else 'DELIVERED'
def tool_track_order(user,args):
    o=orders.get(args.get('order_id'))
    if not o or o['user_id']!=user['id']: return {'error':'order_not_found'}
    return {'order_id':o['id'],'status':order_status(o),'total':o['total'],'items':o['items']}
def tool_cancel_order(user,args):
    o=orders.get(args.get('order_id'))
    if not o or o['user_id']!=user['id']: return {'error':'order_not_found'}
    if order_status(o) in ('OUT_FOR_DELIVERY','DELIVERED'): return {'error':'too_late_to_cancel','status':order_status(o)}
    o['cancelled']=True; return {'order_id':o['id'],'status':'CANCELLED'}
TOOLS={'search_restaurants':tool_search_restaurants,'get_menu':tool_get_menu,'add_to_cart':tool_add_to_cart,'view_cart':tool_view_cart,'preview_order':tool_preview_order,'place_order':tool_place_order,'track_order':tool_cancel_order and tool_track_order,'cancel_order':tool_cancel_order}
TOOL_SCHEMAS=[
 {'name':'search_restaurants','description':'Search restaurants by city/cuisine/query','inputSchema':{'type':'object','properties':{'query':{'type':'string'},'city':{'type':'string'},'cuisine':{'type':'string'},'limit':{'type':'integer'}}}},
 {'name':'get_menu','description':'Get safe menu for a restaurant','inputSchema':{'type':'object','properties':{'restaurant_id':{'type':'string'},'max_price':{'type':'number'},'min_spice':{'type':'integer'}},'required':['restaurant_id']}},
 {'name':'add_to_cart','description':'Add dish; guardrails block allergen/diet/closed','inputSchema':{'type':'object','properties':{'dish_id':{'type':'string'},'quantity':{'type':'integer'}},'required':['dish_id']}},
 {'name':'view_cart','description':'View cart','inputSchema':{'type':'object','properties':{}}},
 {'name':'preview_order','description':'Preview cart, returns confirmation_id','inputSchema':{'type':'object','properties':{}}},
 {'name':'place_order','description':'Place order; requires confirmation_id','inputSchema':{'type':'object','properties':{'confirmation_id':{'type':'string'}},'required':['confirmation_id']}},
 {'name':'track_order','description':'Track order status','inputSchema':{'type':'object','properties':{'order_id':{'type':'string'}},'required':['order_id']}},
 {'name':'cancel_order','description':'Cancel order if not out for delivery','inputSchema':{'type':'object','properties':{'order_id':{'type':'string'}},'required':['order_id']}},
]

# ---- Simple deterministic agent (no LLM key needed; same tools) ----
def agent_reply(user,text,state):
    t=text.lower(); trace=[]
    def call(name,args):
        trace.append({'tool':name,'args':args}); return TOOLS[name](user,args)
    if t.strip() in ('yes','yes please','confirm','place order','ok','okay') and state.get('confirmation_id'):
        r=call('place_order',{'confirmation_id':state['confirmation_id']}); state.pop('confirmation_id',None)
        return (f"Order placed! ID {r.get('order_id')}, total ₹{r.get('total')}. Status: PLACED.",trace)
    if 'make it two' in t or 'make it 2' in t:
        cart=cart_view(user)
        if cart['items']:
            call('add_to_cart',{'dish_id':cart['items'][0]['dish_id'],'quantity':1})
            p=call('preview_order',{}); state['confirmation_id']=p.get('confirmation_id')
            return (f"Made it two. Cart total ₹{p['cart']['total']}. Say yes to place order.",trace)
    if 'less spicy' in t or 'swap' in t:
        cart=cart_view(user)
        if cart['items']:
            old=D[cart['items'][0]['dish_id']]; carts[user['id']]=[]
            menu=call('get_menu',{'restaurant_id':old['restaurant_id']})
            alt=[d for d in menu['dishes'] if d['spice_level']<old['spice_level']]
            if alt:
                call('add_to_cart',{'dish_id':alt[0]['id'],'quantity':1}); p=call('preview_order',{}); state['confirmation_id']=p.get('confirmation_id')
                return (f"Swapped to {alt[0]['name']} (spice {alt[0]['spice_level']}/5), ₹{alt[0]['price']}. Say yes to order.",trace)
    # parse constraints; profile guardrails always apply in code
    m=re.search(r'under\s*₹?\s*(\d+)',t); budget=int(m.group(1)) if m else user.get('budget',500)
    min_spice=4 if 'spicy' in t else 1
    if 'something' in t and not any(c in t for c in ['dosa','biryani','pizza','burger','chinese','north indian','south indian','italian','mexican','thai','continental','mughlai','bengali','punjabi','kerala','andhra','street food','dessert','cafe']):
        pass # budget+diet+spice is enough to act safely
    rests=call('search_restaurants',{'city':user['city'],'limit':20})['restaurants']
    best=None
    for r in rests:
        if not r['is_open']: continue
        menu=call('get_menu',{'restaurant_id':r['id'],'max_price':budget,'min_spice':min_spice})
        for d in menu['dishes']:
            if d['eta_minutes']<=45 and (best is None or d['rating']>best[1]['rating']): best=(r,d)
        if best: break
    if not best:
        return ("I could not find a safe dish matching that. Try a higher budget or different cuisine?",trace)
    r,d=best; carts[user['id']]=[]
    add=call('add_to_cart',{'dish_id':d['id'],'quantity':1})
    if 'error' in add: return (add['message'],trace)
    p=call('preview_order',{}); state['confirmation_id']=p.get('confirmation_id')
    return (f"I found {d['name']} from {r['name']} — ₹{d['price']}, spice {d['spice_level']}/5, ETA ~{d['eta_minutes']} min. Cart preview ready, total ₹{p['cart']['total']}. Say yes to place order, or 'make it two' / 'swap for something less spicy'.",trace)

HTML="""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Twiggy Genie</title>
<style>body{font-family:system-ui;margin:0;background:#fff7ed}header{background:#ea580c;color:#fff;padding:16px}main{display:grid;grid-template-columns:2fr 1fr;gap:16px;padding:16px}@media(max-width:700px){main{grid-template-columns:1fr}}.card{background:#fff;border-radius:12px;padding:16px;box-shadow:0 2px 8px #0002}#msgs{height:55vh;overflow:auto}.msg{margin:8px 0;padding:10px;border-radius:10px;background:#ffedd5}.me{background:#dbeafe;text-align:right}input,button,select{padding:10px;border-radius:8px;border:1px solid #ccc}button{background:#ea580c;color:#fff;border:0;cursor:pointer}pre{white-space:pre-wrap;font-size:12px;background:#111;color:#a7f3d0;padding:10px;border-radius:8px;max-height:30vh;overflow:auto}</style></head>
<body><header><h1>🧞 Twiggy Genie</h1><p>Order food safely — diet & allergen guardrails in code</p></header><main>
<section class=card><div id=msgs></div><form id=f><input id=q size=45 placeholder='order something spicy under 300, no peanuts, vegetarian' required> <button>Send</button></form>
<p><small>Try: spicy under 300 · make it two · swap for something less spicy · yes</small></p><h3>Tool calls</h3><pre id=trace></pre></section>
<aside class=card><h2>Profile</h2><label>Diet <select id=diet><option>veg</option><option>jain</option><option>nonveg</option></select></label><br><br>
<label>Allergen <input id=allergen placeholder='peanut'></label><br><br><label>City <input id=city value=Bengaluru></label><br><br>
<label>Budget ₹ <input id=budget type=number value=500></label><br><br><button id=save>Save profile</button>
<h2>Live cart</h2><div id=cart>Empty</div></aside></main>
<script>
let token='',state={};
async function profile(){let r=await fetch('/api/eval/token',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({diet:diet.value,allergens:allergen.value?[allergen.value]:[],city:city.value,budget:+budget.value})});token=(await r.json()).token;add('Profile saved. What would you like to eat?')}
function add(t,me){let d=document.createElement('div');d.className='msg'+(me?' me':'');d.textContent=t;msgs.appendChild(d);msgs.scrollTop=1e9}
async function cartv(){let r=await fetch('/api/cart',{headers:{Authorization:'Bearer '+token}});let c=await r.json();cart.innerHTML=c.items.length?c.items.map(i=>i.name+' x'+i.quantity+' — ₹'+i.line_total).join('<br>')+'<hr><b>Total ₹'+c.total+'</b>':'Empty'}
save.onclick=profile;profile();
f.onsubmit=async e=>{e.preventDefault();add(q.value,1);let text=q.value;q.value='';
let r=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:JSON.stringify({text,state})});let j=await r.json();state=j.state;add(j.reply);trace.textContent=JSON.stringify(j.trace,null,2);cartv()};
</script></body></html>"""

class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def send_json(self,obj,code=200):
        b=json.dumps(obj).encode(); self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def body(self):
        n=int(self.headers.get('Content-Length',0)); raw=self.rfile.read(n) if n else b'{}'
        try: return json.loads(raw or b'{}')
        except: return {}
    def auth(self):
        h=self.headers.get('Authorization',''); tok=h[7:] if h.startswith('Bearer ') else ''
        uid=tokens.get(tok); return users.get(uid) if uid else None
    def do_GET(self):
        p=urlparse(self.path).path
        if p=='/':
            b=HTML.encode(); self.send_response(200); self.send_header('Content-Type','text/html'); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b); return
        if p=='/health': return self.send_json({'ok':True,'restaurants':len(RESTAURANTS),'dishes':len(DISHES)})
        user=self.auth()
        if p=='/api/restaurants':
            q=parse_qs(urlparse(self.path).query); return self.send_json(tool_search_restaurants(user or {'city':'Bengaluru'}, {k:v[0] for k,v in q.items()}))
        if not user: return self.send_json({'error':'unauthorized'},401)
        if p=='/api/cart': return self.send_json(cart_view(user))
        if p=='/api/profile': return self.send_json(user)
        return self.send_json({'error':'not_found'},404)
    def do_POST(self):
        p=urlparse(self.path).path; data=self.body()
        if p in ('/api/eval/token','/api/auth/signup'):
            profile=data.get('profile',data); user,tok=new_user(profile)
            return self.send_json({'token':tok,'user':user})
        if p=='/api/auth/login':
            # demo login: email creates/loads profile token (documented in README)
            user,tok=new_user(data); return self.send_json({'token':tok,'user':user})
        if p=='/mcp':
            user=self.auth()
            if not user: return self.send_json({'jsonrpc':'2.0','id':data.get('id'),'error':{'code':-32001,'message':'unauthorized: Bearer token required'}},401)
            method=data.get('method'); mid=data.get('id')
            if method=='initialize':
                return self.send_json({'jsonrpc':'2.0','id':mid,'result':{'protocolVersion':'2025-03-26','capabilities':{'tools':{}},'serverInfo':{'name':'twiggy-genie','version':'1.0.0'}}})
            if method=='tools/list':
                return self.send_json({'jsonrpc':'2.0','id':mid,'result':{'tools':TOOL_SCHEMAS}})
            if method=='tools/call':
                name=data.get('params',{}).get('name'); args=data.get('params',{}).get('arguments',{}) or {}
                if name not in TOOLS: return self.send_json({'jsonrpc':'2.0','id':mid,'error':{'code':-32602,'message':'unknown tool'}})
                result=TOOLS[name](user,args)
                return self.send_json({'jsonrpc':'2.0','id':mid,'result':{'content':[{'type':'text','text':json.dumps(result)}],'structuredContent':result,'isError':'error' in result}})
            if method=='ping': return self.send_json({'jsonrpc':'2.0','id':mid,'result':{}})
            return self.send_json({'jsonrpc':'2.0','id':mid,'error':{'code':-32601,'message':'method not found'}})
        user=self.auth()
        if not user: return self.send_json({'error':'unauthorized'},401)
        if p=='/api/chat':
            state=data.get('state',{}) or {}; reply,trace=agent_reply(user,data.get('text',''),state)
            return self.send_json({'reply':reply,'trace':trace,'state':state,'cart':cart_view(user)})
        if p.startswith('/api/tools/'):
            name=p.split('/')[-1]
            if name in TOOLS: return self.send_json(TOOLS[name](user,data))
        return self.send_json({'error':'not_found'},404)

if __name__=='__main__':
    port=int(os.environ.get('PORT','8000')); print(f'Twiggy Genie on http://localhost:{port}')
    ThreadingHTTPServer(('0.0.0.0',port),H).serve_forever()
