import json
import os
from pathlib import Path
from datetime import datetime
import stripe
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from openai import OpenAI

# ==== 改用 OpenRouter（免費模型）====
client = OpenAI(
    api_key=os.environ.get("OPENROUTER_API_KEY", "not-set"),
    base_url="https://openrouter.ai/api/v1",
)

stripe.api_key = os.environ.get("STRIPE_SECRET_KEY", "")
PRODUCT_ID = "prod_VtOSGoKJAJDTjr"
WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
FRONTEND_URL = os.environ.get("RENDER_EXTERNAL_URL", "http://localhost:8000")
FREE_MONTHLY_LIMIT = 5

MODEL_NAME = "google/gemini-2.0-flash-exp:free"

DATA_FILE = Path("data.json")
DATA = json.loads(DATA_FILE.read_text()) if DATA_FILE.exists() else {"users": {}, "history": {}}

def save():
    DATA_FILE.write_text(json.dumps(DATA, ensure_ascii=False, indent=2))

app = FastAPI(title="生意教練")

SYSTEM_PROMPT = """你係一個香港中小企老闆嘅 AI 商業教練。
【風格】用廣東話、短句、直接、講重點，每次回覆 ≤ 150 字，用實際數字。
【行為】需要計數／記帳就 call tool；法律報稅建議搵專業人士。"""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "calculate_runway",
            "description": "計現金可以燒幾多個月",
            "parameters": {
                "type": "object",
                "properties": {"monthly_net_burn": {"type": "number"}},
                "required": ["monthly_net_burn"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_transaction",
            "description": "記一筆收入或支出（更新現金餘額）",
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["income", "expense"]},
                    "amount": {"type": "number"},
                    "note": {"type": "string"},
                },
                "required": ["type", "amount"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_financial_summary",
            "description": "攞用戶財務摘要",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

def execute_tool(user_id: str, name: str, args: dict) -> dict:
    user = DATA["users"].setdefault(user_id, {})
    if name == "calculate_runway":
        burn = args.get("monthly_net_burn", 0)
        cash = user.get("cash") or 0
        if burn <= 0:
            return {"error": "每月淨燒錢要係正數"}
        return {"months_of_runway": round(cash / burn, 1), "cash": cash}
    if name == "add_transaction":
        tx = user.setdefault("transactions", [])
        tx.append({"type": args["type"], "amount": args["amount"], "note": args.get("note", "")})
        delta = args["amount"] if args["type"] == "income" else -args["amount"]
        user["cash"] = (user.get("cash") or 0) + delta
        save()
        return {"ok": True, "new_cash": user["cash"]}
    if name == "get_financial_summary":
        return {
            "business_type": user.get("business_type"),
            "stage": user.get("stage"),
            "cash": user.get("cash") or 0,
            "fixed_cost": user.get("fixed_cost") or 0,
            "is_pro": user.get("is_pro", False),
        }
    return {"error": f"unknown tool: {name}"}

def coach(user_id: str, message: str, history: list, user_data: dict) -> str:
    context = f"""
【用戶檔案】
生意類型：{user_data.get('business_type') or '未設定'}
階段：{user_data.get('stage') or '未設定'}
現金：HK${user_data.get('cash') or 0}
每月固定成本：HK${user_data.get('fixed_cost') or 0}
方案：{"Pro" if user_data.get("is_pro") else "免費版"}
"""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT + context},
        *history[-20:],
        {"role": "user", "content": message},
    ]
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
    if not WEBHOOK_SECRET:
        return {"ok": True}
    try:
        event = stripe.Webhook.construct_event(payload, sig, WEBHOOK_SECRET)
    except Exception as e:
        raise HTTPException(400, f"invalid webhook: {e}")
    obj = event["data"]["object"]
    uid = (obj.get("metadata") or {}).get("user_id")
    if event["type"] == "checkout.session.completed" and uid:
        DATA["users"].setdefault(uid, {})["is_pro"] = True
        save()
    elif event["type"] == "customer.subscription.deleted" and uid:
        DATA["users"].setdefault(uid, {})["is_pro"] = False
        save()
    return {"ok": True}

class ProfileUpdate(BaseModel):
    user_id: str
    business_type: str | None = None
    stage: str | None = None
    cash: float | None = None
    fixed_cost: float | None = None

class ChatRequest(BaseModel):
    user_id: str
    message: str

class ChatResponse(BaseModel):
    reply: str

@app.post("/profile")
def update_profile(p: ProfileUpdate):
    user = DATA["users"].setdefault(p.user_id, {})
    for f in ["business_type", "stage", "cash", "fixed_cost"]:
        v = getattr(p, f)
        if v is not None:
            user[f] = v
    save()
    return {"ok": True, "profile": user}

@app.get("/profile/{user_id}")
def get_profile(user_id: str):
    u = DATA["users"].get(user_id, {})
    return {**u, "is_pro": u.get("is_pro", False)}

@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    user = DATA["users"].setdefault(req.user_id, {})
    if not user.get("is_pro"):
        ym = datetime.now().strftime("%Y-%m")
        usage = user.setdefault("usage", {})
        if usage.get("month") != ym:
            usage["month"] = ym
            usage["count"] = 0
        if usage["count"] >= FREE_MONTHLY_LIMIT:
            raise HTTPException(402, "免費額度用完，升級 Pro 無限用")
        usage["count"] += 1
        save()

    history = DATA["history"].get(req.user_id, [])
    reply = coach(req.user_id, req.message, history, user)
    history.append({"role": "user", "content": req.message})
    history.append({"role": "assistant", "content": reply})
    DATA["history"][req.user_id] = history[-50:]
    save()
    return ChatResponse(reply=reply)

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="zh-HK">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>生意教練</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; height: 100vh; display: flex; }
  .sidebar { width: 240px; background: #1e293b; padding: 16px; border-right: 1px solid #334155; overflow-y: auto; }
  .sidebar h2 { font-size: 12px; color: #94a3b8; margin-bottom: 10px; text-transform: uppercase; }
  .field { margin-bottom: 10px; }
  .field label { display: block; font-size: 12px; color: #94a3b8; margin-bottom: 4px; }
  .field input, .field select { width: 100%; padding: 8px; background: #0f172a; border: 1px solid #334155; border-radius: 6px; color: #e2e8f0; font-size: 13px; }
  #upgrade-btn { width: 100%; margin-top: 8px; padding: 10px; background: #10b981; border: none; border-radius: 6px; color: #fff; font-weight: 700; cursor: pointer; }
  main { flex: 1; display: flex; flex-direction: column; min-width: 0; }
  header { padding: 14px 20px; border-bottom: 1px solid #334155; background: #1e293b; font-weight: 700; }
  #messages { flex: 1; overflow-y: auto; padding: 20px; display: flex; flex-direction: column; gap: 12px; }
  .msg { max-width: 80%; padding: 10px 14px; border-radius: 12px; line-height: 1.5; font-size: 14px; white-space: pre-wrap; }
  .user { align-self: flex-end; background: #3b82f6; color: #fff; }
  .assistant { align-self: flex-start; background: #1e293b; border: 1px solid #334155; }
  .input-row { padding: 12px 20px; display: flex; gap: 8px; border-top: 1px solid #334155; background: #1e293b; }
  #input { flex: 1; padding: 10px 14px; background: #0f172a; border: 1px solid #334155; border-radius: 8px; color: #e2e8f0; }
  #send { padding: 10px 20px; background: #3b82f6; border: none; border-radius: 8px; color: #fff; font-weight: 600; cursor: pointer; }
</style>
</head>
<body>
  <aside class="sidebar">
    <h2>你嘅檔案</h2>
    <div class="field"><label>生意類型</label><input id="business_type" placeholder="餐廳 / 網店"></div>
    <div class="field"><label>階段</label>
      <select id="stage"><option value="">-- 選擇 --</option><option value="idea">Idea</option><option value="startup">初創</option><option value="growing">成長</option><option value="mature">成熟</option></select>
    </div>
    <div class="field"><label>現金 (HK$)</label><input id="cash" type="number"></div>
    <div class="field"><label>每月固定成本 (HK$)</label><input id="fixed_cost" type="number"></div>
    <div class="field">
      <label>方案</label>
      <div id="plan-status">載入中...</div>
      <button id="upgrade-btn">升級 Pro — HK$48/月</button>
    </div>
  </aside>
  <main>
    <header>💼 生意教練</header>
    <div id="messages"></div>
    <div class="input-row">
      <input id="input" placeholder="同教練傾偈..." autofocus>
      <button id="send">發送</button>
    </div>
  </main>
<script>
  const userId = localStorage.getItem("userId") || (() => {
    const id = crypto.randomUUID(); localStorage.setItem("userId", id); return id;
  })();
  const msgs = document.getElementById("messages");
  const input = document.getElementById("input");
  const sendBtn = document.getElementById("send");

  async function loadProfile() {
    const res = await fetch(`/profile/${userId}`);
    const p = await res.json();
    for (const k of ["business_type", "stage", "cash", "fixed_cost"]) {
      if (p[k] !== undefined && p[k] !== null) document.getElementById(k).value = p[k];
    }
    updatePlanUI(p.is_pro);
  }

  function updatePlanUI(isPro) {
    document.getElementById("plan-status").textContent = isPro ? "✅ Pro（無限用）" : "免費版（每月 5 條）";
    document.getElementById("upgrade-btn").textContent = isPro ? "已開通 Pro" : "升級 Pro — HK$48/月";
    document.getElementById("upgrade-btn").disabled = isPro;
  }

  async function saveProfile() {
    await fetch("/profile", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: userId,
        business_type: document.getElementById("business_type").value || null,
        stage: document.getElementById("stage").value || null,
        cash: parseFloat(document.getElementById("cash").value) || null,
        fixed_cost: parseFloat(document.getElementById("fixed_cost").value) || null,
      }),
    });
  }
  ["business_type", "stage", "cash", "fixed_cost"].forEach(id =>
    document.getElementById(id).addEventListener("change", saveProfile)
  );

  document.getElementById("upgrade-btn").onclick = async () => {
    const r = await fetch("/billing/checkout", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: userId }),
    });
    const d = await r.json();
    location.href = d.url;
  };

  function addMessage(role, text) {
    const div = document.createElement("div");
    div.className = "msg " + role;
    div.textContent = text;
    msgs.appendChild(div);
    msgs.scrollTop = msgs.scrollHeight;
    return div;
  }

  async function sendMessage() {
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    addMessage("user", text);
    sendBtn.disabled = true;
    const typing = addMessage("assistant", "思考中...");
    try {
      const res = await fetch("/chat", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: userId, message: text }),
      });
      if (res.status === 402) {
        typing.textContent = "🔒 免費額度用完，請升級 Pro（HK$48/月）";
        return;
      }
      const data = await res.json();
      typing.textContent = data.reply || "（冇回應）";
      await loadProfile();
    } catch (e) {
      typing.textContent = "錯誤：" + e.message;
    } finally {
      sendBtn.disabled = false;
      input.focus();
    }
  }
  sendBtn.onclick = sendMessage;
  input.addEventListener("keydown", e => { if (e.key === "Enter") sendMessage(); });

  (async () => {
    await loadProfile();
    const params = new URLSearchParams(location.search);
    if (params.get("paid") === "1" && params.get("session_id")) {
      await fetch(`/billing/verify?session_id=${params.get("session_id")}&user_id=${userId}`);
      history.replaceState({}, "", "/");
      await loadProfile();
    }
  })();
</script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
def index():
    return HTML_PAGE
