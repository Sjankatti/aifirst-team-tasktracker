/* AI FIRST Team front end: model choice (Built-in / Local / Cloud) and the managers' AI settings page.
   Classic script; see index.html for load order. */
"use strict";

/* ---------------------------------------------------------------- the person's model choice */
const AI_MODE_LABELS = { auto: "Automatic", builtin: "Built-in (no AI model)", local: "Local model", cloud: "Cloud model" };
function getAIMode() {
  let m = S.aiMode;
  if (!m) { try { m = localStorage.getItem("aiMode"); } catch { /* storage unavailable */ } }
  return ["auto", "builtin", "local", "cloud"].includes(m) ? m : "auto";
}
function setAIMode(m) {
  S.aiMode = m;
  try { localStorage.setItem("aiMode", m); } catch { /* storage unavailable: keep for this visit */ }
}
function aiModeLabel(m) {
  const models = S.aiModes?.models || {};
  return m === "local" || m === "cloud" ? `${AI_MODE_LABELS[m]}${models[m] ? ` (${models[m]})` : ""}` : AI_MODE_LABELS[m] || m;
}
function providerLabel(p) {
  if (!p || p === "builtin") return "Built-in assistant (no AI model)";
  const [kind, model] = p.split(":");
  return kind === "local" ? `Local model · ${model}` : kind === "cloud" ? `Cloud model · ${model}` : p;
}

async function loadAIModes() {
  try { S.aiModes = await api("GET", "/api/ai/modes"); } catch { S.aiModes = { builtin: true, local: false, cloud: false, default: "auto", models: {} }; }
  renderModePicker();
  return S.aiModes;
}

/* The picker in the assistant panel header */
function renderModePicker() {
  const sel = $("#aiMode");
  if (!sel || !S.aiModes) return;
  const am = S.aiModes, cur = getAIMode();
  const opts = [["auto", `Automatic${am.default && am.default !== "auto" ? ` (${AI_MODE_LABELS[am.default]})` : ""}`], ["local", aiModeLabel("local")], ["cloud", aiModeLabel("cloud")], ["builtin", AI_MODE_LABELS.builtin]];
  sel.innerHTML = opts.map(([v, l]) => `<option value="${v}" ${v === cur ? "selected" : ""} ${v !== "auto" && v !== "builtin" && !am[v] ? "disabled" : ""}>${esc(l)}${v !== "auto" && v !== "builtin" && !am[v] ? " — not set up" : ""}</option>`).join("");
  if ((cur === "local" || cur === "cloud") && !am[cur]) { sel.value = "auto"; setAIMode("auto"); }
  const prov = $("#aiProvider");
  if (prov) prov.textContent = am.local || am.cloud ? [am.local && "local", am.cloud && "cloud"].filter(Boolean).join(" + ") : "built-in";
}

/* ---------------------------------------------------------------- AI settings page (managers) */
async function pageAISettings() {
  const s = await api("GET", "/api/ai/settings");
  const L = s.local, C = s.cloud;
  const opt = (v, cur, label) => `<option value="${v}" ${v === cur ? "selected" : ""}>${esc(label)}</option>`;
  main().innerHTML = `<div class="page-head"><div><h1>AI settings</h1><p class="muted">Choose the language models the assistant, task analysis and knowledge base use. Each person can then pick Local or Cloud in the assistant.</p></div></div>
    ${s.environment_default ? `<p class="callout">Server default from environment variables: <strong>${esc(s.environment_default.mode)}</strong> · ${esc(s.environment_default.kind)} · ${esc(s.environment_default.model)}. Settings saved here take priority.</p><br>` : ""}
    <form id="aiForm" novalidate class="grid">
      <fieldset class="endpoint-card"><legend>🖥 Local model</legend>
        <p class="small muted">A model server your team runs, for example Ollama on a lab machine or the DGX. Task data stays on that machine.
          The app server must be able to reach the address: on the hosted site (Vercel) use the machine's public or tunnel address — <span class="mono">localhost</span> would mean Vercel's own server, not your PC.</p>
        <label class="check"><input type="checkbox" name="local_enabled" ${L.enabled ? "checked" : ""}> Use a local model</label>
        <div class="form-grid">
          <div class="field"><label for="lk">Server type</label><select id="lk" name="local_kind">${opt("ollama", L.kind, "Ollama")}${opt("openai_compatible", L.kind, "OpenAI-compatible (vLLM, LM Studio, llama.cpp)")}</select></div>
          <div class="field"><label for="lu">Server address</label><input id="lu" name="local_base_url" type="url" maxlength="300" value="${esc(L.base_url)}" placeholder="http://dgx-lab.dsu.local:11434"></div>
          <div class="field"><label for="lm">Model</label><input id="lm" name="local_model" maxlength="120" value="${esc(L.model)}" placeholder="${esc(s.defaults.local_model)}"></div>
          <div class="field"><label for="lkey">API key (optional)</label><input id="lkey" name="local_api_key" type="password" autocomplete="off" maxlength="400" placeholder="${L.has_key ? "Saved " + esc(L.key_hint || "") + " — leave blank to keep" : "Usually not needed"}">
            ${L.has_key ? `<label class="check small"><input type="checkbox" name="local_key_clear"> Remove saved key</label>` : ""}</div>
        </div>
        <button type="button" class="btn btn-sm" data-test="local">Test local model</button><div class="test-result" id="tr-local" role="status"></div>
      </fieldset>

      <fieldset class="endpoint-card"><legend>☁ Cloud model</legend>
        <p class="small muted">A hosted provider. Task text and retrieved passages are sent to the provider (emails, phone numbers and ID numbers are removed first).</p>
        <label class="check"><input type="checkbox" name="cloud_enabled" ${C.enabled ? "checked" : ""}> Use a cloud model</label>
        <div class="form-grid">
          <div class="field"><label for="ck">Provider</label><select id="ck" name="cloud_kind">${opt("anthropic", C.kind, "Anthropic (Claude)")}${opt("openai", C.kind, "OpenAI")}${opt("openai_compatible", C.kind, "OpenAI-compatible (OpenRouter, Groq, Azure…)")}</select></div>
          <div class="field"><label for="cm">Model</label><input id="cm" name="cloud_model" maxlength="120" value="${esc(C.model)}" placeholder="${esc(s.defaults.cloud_model[C.kind] || "model name")}"></div>
          <div class="field"><label for="cu">API address (only for OpenAI-compatible)</label><input id="cu" name="cloud_base_url" type="url" maxlength="300" value="${esc(C.base_url)}" placeholder="https://openrouter.ai/api/v1"></div>
          <div class="field"><label for="ckey">API key</label><input id="ckey" name="cloud_api_key" type="password" autocomplete="off" maxlength="400" placeholder="${C.has_key ? "Saved " + esc(C.key_hint || "") + " — leave blank to keep" : "Paste the provider's API key"}">
            ${C.has_key ? `<label class="check small"><input type="checkbox" name="cloud_key_clear"> Remove saved key</label>` : ""}</div>
        </div>
        <p class="small muted">Keys are encrypted on the server and never shown again.</p>
        <button type="button" class="btn btn-sm" data-test="cloud">Test cloud model</button><div class="test-result" id="tr-cloud" role="status"></div>
      </fieldset>

      <fieldset class="endpoint-card"><legend>⚙ Behaviour</legend>
        <div class="form-grid">
          <div class="field"><label for="dm">Default for everyone</label><select id="dm" name="default_mode">${opt("auto", s.default_mode, "Automatic: local first, then cloud")}${opt("local", s.default_mode, "Local model")}${opt("cloud", s.default_mode, "Cloud model")}${opt("builtin", s.default_mode, "Built-in only (no AI model)")}</select></div>
          <div class="field"><label class="check"><input type="checkbox" name="fallback_to_other" ${s.fallback_to_other ? "checked" : ""}> If the chosen model is unavailable, try the other one</label></div>
        </div>
      </fieldset>

      <fieldset class="endpoint-card"><legend>🔎 Knowledge base search (embeddings)</legend>
        <p class="small muted">Keyword search always works. Add an embedding model for meaning-based search ("how do I get my certificate verified" also finds "validation of credentials").</p>
        <div class="form-grid">
          <div class="field"><label for="es">Embedding model from</label><select id="es" name="embed_source">${opt("none", s.embeddings.source, "Off — keyword search only")}${opt("local", s.embeddings.source, "Local server")}${opt("cloud", s.embeddings.source, "Cloud provider (OpenAI or compatible)")}</select></div>
          <div class="field"><label for="em">Embedding model</label><input id="em" name="embed_model" maxlength="120" value="${esc(s.embeddings.model)}" placeholder="local: ${esc(s.defaults.embed_model.local)} · cloud: ${esc(s.defaults.embed_model.cloud)}"></div>
        </div>
        <button type="button" class="btn btn-sm" data-test="embeddings">Test embeddings</button><div class="test-result" id="tr-embeddings" role="status"></div>
      </fieldset>
      <div class="action-bar"><button class="btn btn-primary" type="submit" id="aiSave">Save settings</button></div>
    </form>`;
  const form = $("#aiForm");
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = form.elements;
    const key = (name, clear) => (f[clear]?.checked ? "" : f[name].value.trim() ? f[name].value.trim() : null);
    const body = {
      default_mode: f.default_mode.value, fallback_to_other: f.fallback_to_other.checked,
      local_enabled: f.local_enabled.checked, local_kind: f.local_kind.value, local_base_url: f.local_base_url.value.trim(),
      local_model: f.local_model.value.trim(), local_api_key: key("local_api_key", "local_key_clear"),
      cloud_enabled: f.cloud_enabled.checked, cloud_kind: f.cloud_kind.value, cloud_base_url: f.cloud_base_url.value.trim(),
      cloud_model: f.cloud_model.value.trim(), cloud_api_key: key("cloud_api_key", "cloud_key_clear"),
      embed_source: f.embed_source.value, embed_model: f.embed_model.value.trim(),
    };
    try { await withBusy($("#aiSave"), () => api("PUT", "/api/ai/settings", body)); toast("AI settings saved"); await loadAIModes(); pageAISettings(); }
    catch (e) { formError(form, e.message); }
  });
  $$("[data-test]", form).forEach((b) => b.addEventListener("click", async () => {
    const out = $(`#tr-${b.dataset.test}`);
    out.className = "test-result"; out.textContent = "Testing the saved settings…";
    try {
      const r = await withBusy(b, () => api("POST", "/api/ai/settings/test", { target: b.dataset.test }));
      out.className = `test-result ${r.ok ? "ok" : "fail"}`;
      out.textContent = `${r.ok ? "✔" : "✖"} ${r.message}${r.ms != null ? ` (${r.ms} ms)` : ""}`;
    } catch (e) { out.className = "test-result fail"; out.textContent = e.message; }
  }));
}
