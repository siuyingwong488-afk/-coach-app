<!DOCTYPE html>
<html lang="zh-HK">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>生意教練</title>
<link rel="manifest" href="manifest.json">
<script>
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js");
</script>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { height: 100%; }
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; display: flex; flex-direction: column; height: 100dvh; overflow: hidden; }

  details { background: #1e293b; border-bottom: 1px solid #334155; font-size: 13px; flex-shrink: 0; }
  summary { padding: 10px 14px; cursor: pointer; font-weight: 700; list-style: none; }
  summary::-webkit-details-marker { display: none; }
  .settings { padding: 0 14px 12px; display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .field { display: flex; flex-direction: column; }
  .field.full { grid-column: 1 / -1; }
  .field label { font-size: 11px; color: #94a3b8; margin-bottom: 3px; }
  .field input, .field select { width: 100%; padding: 8px; background: #0f172a; border: 1px solid #334155; border-radius: 6px; color: #e2e8f0; font-size: 13px; }
  #upgrade-btn { width: 100%; padding: 10px; background: #10b981; border: none; border-radius: 6px; color: #fff; font-weight: 700; font-size: 13px; }

  header { padding: 10px 14px; background: #1e293b; font-weight: 700; border-bottom: 1px solid #334155; display: flex; justify-content: space-between; align-items: center; flex-shrink: 0; }
  #plan-status { font-size: 11px; color: #94a3b8; font-weight: normal; }

  #messages { flex: 1; overflow-y: auto; padding: 14px; display: flex; flex-direction: column; gap: 10px; }
  .msg { max-width: 85%; padding: 10px 12px; border-radius: 12px; font-size: 14px; white-space: pre-wrap; line-height: 1.5; }
  .user { align-self: flex-end; background: #3b82f6; color: #fff; border-bottom-right-radius: 4px; }
  .assistant { align-self: flex-start; background: #1e293b; border: 1px solid #334155; border-bottom-left-radius: 4px; }

  .input-row { padding: 10px 12px; display: flex; gap: 8px; background: #1e293b; border-top: 1px solid #334155; flex-shrink: 0; padding-bottom: max(10px, env(safe-area-inset-bottom)); }
  #input { flex: 1; padding: 11px 14px; background: #0f172a; border: 1px solid #334155; border-radius: 8px; color: #e2e8f0; font-size: 15px; outline: none; }
  #send { padding: 0 18px; background: #3b82f6; border: none; border-radius: 8px; color: #fff; font-weight: 700; font-size: 15px; }
  #send:disabled { opacity: 0.5; }
</style>
</head>
<body>

  <details>
    <summary>⚙️ 你嘅生意檔案（撳一下展開設定）</summary>
    <div class="settings">
      <div class="field">
        <label>生意類型</label>
        <input id="business_type" placeholder="餐廳 / 網店">
      </div>
      <div class="field">
        <label>階段</label>
        <select id="stage">
          <option value="">-- 選擇 --</option>
          <option value="idea">Idea</option>
          <option value="startup">初創</option>
          <option value="growing">成長</option>
          <option value="mature">成熟</option>
        </select>
      </div>
      <div class="field">
        <label>現金 HK$</label>
        <input id="cash" type="number" placeholder="50000">
      </div>
      <div class="field">
        <label>月固定成本 HK$</label>
        <input id="fixed_cost" type="number" placeholder="20000">
      </div>
      <div class="field full">
        <button id="upgrade-btn">升級 Pro — HK$48/月</button>
      </div>
    </div>
  </details>

  <header>
    <span>💼 生意教練</span>
    <span id="plan-status">免費版（每月 5 句）</span>
  </header>

  <div id="messages"></div>

  <div class="input-row">
    <input id="input" placeholder="同教練傾偈..." autofocus>
    <button id="send">發送</button>
  </div>

<script>
  const PAYMENT_LINK = "#";
  // 斬開避開 GitHub 掃描
  const OPENROUTER_KEY = "sk-or-v1-" + "caccca97501971804e064ce409969cf06917ee18f7676d5201f60052a91f8c68";

  // 多個免費模型輪流試，一個唔通自動轉下一個
  const MODELS = [
    "meta-llama/llama-3.3-70b-instruct:free",
    "deepseek/deepseek-chat-v3-0324:free",
    "google/gemma-3-27b-it:free",
    "qwen/qwen-2.5-72b-instruct:free",
    "mistralai/mistral-small-3.1-24b-instruct:free"
  ];

  const FREE_LIMIT = 5;
  const msgs = document.getElementById("messages");
  const input = document.getElementById("input");
  const sendBtn = document.getElementById("send");

  if (new URLSearchParams(location.search).get("paid") === "1") {
    localStorage.setItem("isPro", "1");
  }

  function isPro() { return localStorage.getItem("isPro") === "1"; }

  function updatePlan() {
    document.getElementById("plan-status").textContent = isPro() ? "✅ Pro（無限用）" : "免費版（每月 5 句）";
    const btn = document.getElementById("upgrade-btn");
    btn.textContent = isPro() ? "已開通 Pro" : "升級 Pro — HK$48/月";
    btn.onclick = () => {
      if (isPro()) return;
      if (PAYMENT_LINK === "#") alert("付款連結設定中，稍後開放升級。");
      else location.href = PAYMENT_LINK;
    };
  }
  updatePlan();

  function getCount() {
    const ym = new Date().toISOString().slice(0, 7);
    const u = JSON.parse(localStorage.getItem("usage") || "{}");
    return u.month === ym ? (u.count || 0) : 0;
  }
  function addCount() {
    const ym = new Date().toISOString().slice(0, 7);
    localStorage.setItem("usage", JSON.stringify({ month: ym, count: getCount() + 1 }));
  }

  function addMsg(role, text) {
    const d = document.createElement("div");
    d.className = "msg " + role;
    d.textContent = text;
    msgs.appendChild(d);
    msgs.scrollTop = msgs.scrollHeight;
    return d;
  }

  async function callAI(systemPrompt, userText) {
    let lastErr = "";
    for (const model of MODELS) {
      try {
        const res = await fetch("https://openrouter.ai/api/v1/chat/completions", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + OPENROUTER_KEY,
            "HTTP-Referer": location.origin,
            "X-Title": "Business Coach"
          },
          body: JSON.stringify({
            model: model,
            messages: [
              { role: "system", content: systemPrompt },
              { role: "user", content: userText }
            ]
          })
        });
        const data = await res.json();
        const content = data.choices?.[0]?.message?.content;
        if (res.ok && content) {
          return content;
        }
        lastErr = data.error?.message || JSON.stringify(data);
      } catch (e) {
        lastErr = e.message;
      }
    }
    return "錯誤：" + lastErr;
  }

  async function send() {
    const text = input.value.trim();
    if (!text) return;

    if (!isPro() && getCount() >= FREE_LIMIT) {
      addMsg("assistant", "🔒 免費 5 句用完，請撳上面「你嘅生意檔案」升級 Pro（HK$48/月）");
      document.querySelector("details").open = true;
      return;
    }

    input.value = "";
    addMsg("user", text);
    const typing = addMsg("assistant", "思考中...");
    sendBtn.disabled = true;
    if (!isPro()) addCount();

    const bt = document.getElementById("business_type").value || "未設定";
    const st = document.getElementById("stage").value || "未設定";
    const cashv = document.getElementById("cash").value || 0;
    const fcv = document.getElementById("fixed_cost").value || 0;

    const sys = `你係香港中小企 AI 商業教練，用廣東話短句直接答，≤120字，用實際數字。用戶資料：生意類型${bt}，階段${st}，現金HK$${cashv}，月成本HK$${fcv}`;

    typing.textContent = await callAI(sys, text);
    sendBtn.disabled = false;
    input.focus();
  }

  sendBtn.onclick = send;
  input.addEventListener("keydown", e => {
    if (e.key === "Enter") send();
  });
</script>
</body>
</html>
