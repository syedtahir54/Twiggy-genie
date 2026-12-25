import app

def user(**kw):
    p={'diet':'veg','allergens':['peanut'],'city':'Bengaluru','budget':500}; p.update(kw)
    return app.new_user(p)[0]

def test_allergen_blocked():
    u=user(); bad=[d for d in app.DISHES if 'peanut' in d['allergens'] and app.R[d['restaurant_id']]['is_open']][0]
    assert 'error' in app.tool_add_to_cart(u,{'dish_id':bad['id']})

def test_diet_blocked():
    u=user(); bad=[d for d in app.DISHES if d['veg_type']=='nonveg' and app.R[d['restaurant_id']]['is_open']][0]
    assert 'error' in app.tool_add_to_cart(u,{'dish_id':bad['id']})

def test_place_order_needs_confirmation():
    u=user(); assert 'error' in app.tool_place_order(u,{'confirmation_id':'fake'})

def test_full_flow():
    u=user(); menu=app.tool_get_menu(u,{'restaurant_id':'R001'})
    assert menu['dishes']
    app.tool_add_to_cart(u,{'dish_id':menu['dishes'][0]['id']})
    p=app.tool_preview_order(u,{}); o=app.tool_place_order(u,{'confirmation_id':p['confirmation_id']})
    assert o['status']=='PLACED'
    assert app.tool_track_order(u,{'order_id':o['order_id']})['status']=='PLACED'

def test_per_user_isolation():
    a=user(); b=user()
    menu=app.tool_get_menu(a,{'restaurant_id':'R001'})
    app.tool_add_to_cart(a,{'dish_id':menu['dishes'][0]['id']})
    assert app.cart_view(b)['items']==[]
