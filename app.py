mport json
    resp = client.chat.completions.create(
        model=MODEL_NAME, messages=messages, tools=TOOLS, tool_choice="auto"
    )
    msg = resp.choices[0].message
    if msg.tool_calls:
        assistant_msg = {
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {"id": c.id, "type": "function",
                 "function": {"name": c.function.name, "arguments": c.function.arguments}}
                for c in msg.tool_calls
            ],
        }
        tool_results = []
        for c in msg.tool_calls:
            try:
                args = json.loads(c.function.arguments or "{}")
            except Exception:
                args = {}
            result = execute_tool(user_id, c.function.name, args)
            tool_results.append({
                "role": "tool", "tool_call_id": c.id,
                "content": json.dumps(result, ensure_ascii=False),
            })
        messages += [assistant_msg, *tool_results]
        resp = client.chat.completions.create(model=MODEL_NAME, messages=messages)
        msg = resp.choices[0].message
    return msg.content or ""

_PRICE_CACHE = {}

def get_price_id() -> str:
    if "id" in _PRICE_CACHE:
        return _PRICE_CACHE["id"]
    prices = stripe.Price.list(product=PRODUCT_ID, active=True, limit=1).data
    if not prices:
        raise HTTPException(400, "Stripe 產品未設定價格")
    _PRICE_CACHE["id"] = prices[0].id
    return prices[0].id

class CheckoutReq(BaseModel):
    user_id: str

@app.post("/billing/checkout")
def create_checkout(req: CheckoutReq):
    user = DATA["users"].setdefault(req.user_id, {})
    if not user.get("stripe_customer_id"):
        customer = stripe.Customer.create(metadata={"user_id": req.user_id})
        user["stripe_customer_id"] = customer.id
        save()
    session = stripe.checkout.Session.create(
        customer=user["stripe_customer_id"],
        mode="subscription",
        line_items=[{"price": get_price_id(), "quantity": 1}],
        success_url=f"{FRONTEND_URL}/?paid=1&session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{FRONTEND_URL}/?paid=0",
        metadata={"user_id": req.user_id},
    )
    return {"url": session.url}

@app.get("/billing/verify")
def verify_session(session_id: str, user_id: str):
    session = stripe.checkout.Session.retrieve(session_id)
    if session.payment_status in ("paid", "no_payment_required") or session.status == "complete":
        user = DATA["users"].setdefault(user_id, {})
        user["is_pro"] = True
        user["subscription_id"] = session.subscription
        save()
        return {"is_pro": True}
    return {"is_pro": False}

@app.get("/billing/status/{user_id}")
def billing_status(user_id: str):
    return {"is_pro": DATA["users"].get(user_id, {}).get("is_pro", False)}

@app.post("/billing/webhook")
async def stripe_webhook(request: Request):
    payload = await request.body()
    sig = request.headers.get("stripe-signature")
    

</head>
<body>
  <aside class="sidebar">
    <h2>你嘅檔案</h2>
    <div class="field"><label>生意類型</label><input id="business_type" placeholder="餐廳 / 網店"></div>
    <div class="field"><label>階段</label>
      <select id="stage"><option value="">-- 選擇 --</option><option value="idea">Idea</option><option value="startup">初創</option><option value="growing">成長</option><option value="mature">成熟</option></select>
    </div>
