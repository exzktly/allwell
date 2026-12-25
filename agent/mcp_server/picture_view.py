"""The picture of a tool's answer shown in the chat itself, by clients that have *MCP Apps* (``io.modelcontextprotocol/ui``).

The tools that draw name :data:`URI`; such a client puts the page in a frame under the call and posts it the answer. A client
without it ignores the name, and one that names it and shows nothing loses nothing: the answer has the picture and its files
(``agent/pictures.py``) all the same. The page takes the image in either of the
two forms clients send it in (MCP's own, and the ``source`` of Claude's API), and when the answer reaches it without one, reads
the picture from this server (:data:`PICTURE`). It loads nothing from anywhere else.
"""

from __future__ import annotations

URI = "ui://allwell/picture-3.html"
#: Where the page reads a picture the client kept back, by its file's name.
PICTURE = "allwell://picture/{name}"
META = {"ui": {"resourceUri": URI}}


def meta_of(tool) -> dict | None:
    """What names the page on *tool*, for one whose answer has a picture."""
    draws = "PictureAnswer" in str(tool.__annotations__["return"]) or tool.__name__ == "try_segmentation"
    return META if draws else None


PAGE = """<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0;background:transparent;font-family:system-ui,sans-serif}img{display:block;max-width:100%;height:auto;margin:0 0 8px;cursor:zoom-in}</style>
</head><body><div id="shown"></div><script>
const shown = document.getElementById("shown");
let full = false;
const post = m => parent.postMessage({jsonrpc: "2.0", ...m}, "*");
const waiting = {};
let asked = 10;
const ask = (method, params, then) => { waiting[++asked] = then; post({id: asked, method, params}); };
const size = () => post({method: "ui/notifications/size-changed",
  params: {width: Math.ceil(document.documentElement.scrollWidth), height: Math.max(1, Math.ceil(shown.getBoundingClientRect().height))}});
// Some hosts pass an image as MCP has it, others as Claude's own API has it: {source: {media_type, data}}.
const bytes = c => typeof c.data === "string" ? c.data : c.source && typeof c.source.data === "string" ? c.source.data
  : c.resource && typeof c.resource.blob === "string" ? c.resource.blob : "";
const draw = data => {
  const img = document.createElement("img");
  img.onload = size;
  img.onclick = () => ask("ui/request-display-mode", {mode: full ? "inline" : "fullscreen"}, r => { full = !!r && r.mode === "fullscreen"; });
  img.src = "data:image/" + (data.startsWith("/9j/") ? "jpeg" : "png") + ";base64," + data;
  return img;
};
const named = answer => {
  if (answer.structuredContent && answer.structuredContent.picture_files) return answer.structuredContent.picture_files;
  for (const c of answer.content || []) try { const said = JSON.parse(c.text); if (said.picture_files) return said.picture_files; } catch (e) {}
  return [];
};
const show = answer => {
  const all = answer.content || [], held = all.filter(c => c && c.type !== "text").map(bytes).filter(Boolean), files = named(answer);
  shown.replaceChildren(...held.map(draw));
  size();
  if (held.length) return;
  // The host kept the picture back, so the server is asked for each by its name.
  const places = files.map(() => { const d = document.createElement("div"); shown.append(d); return d; });
  files.forEach((file, n) => {
    const missing = () => { places[n].textContent = "Picture not shown here (got: " + (all.map(c => c.type + ":" + Object.keys(c)).join("; ") || "nothing") + "). " + file; size(); };
    const late = setTimeout(missing, 10000);
    ask("resources/read", {uri: "allwell://picture/" + encodeURIComponent(file.split(/[\\\\/]/).pop())}, got => {
      clearTimeout(late);
      const data = got && got.contents && got.contents[0] && got.contents[0].blob;
      if (data) places[n].replaceChildren(draw(data)); else missing();
    });
  });
};
addEventListener("message", event => {
  const m = event.data;
  if (event.source !== parent || !m || m.jsonrpc !== "2.0") return;
  if (!m.method && waiting[m.id]) { const then = waiting[m.id]; delete waiting[m.id]; then(m.result); return; }
  if (m.id === 1 && !m.method) { post({method: "ui/notifications/initialized", params: {}}); size(); return; }
  if (m.method === "ui/notifications/tool-result") {
    show(m.params || {});
  } else if (m.method && m.id !== undefined) post({id: m.id, result: {}});
});
addEventListener("resize", size);
post({id: 1, method: "ui/initialize", params: {protocolVersion: "2026-01-26", appInfo: {name: "allwell-picture", version: "1"},
  appCapabilities: {availableDisplayModes: ["inline", "fullscreen"]}, clientInfo: {name: "allwell-picture", version: "1"}, capabilities: {}}});
</script></body></html>
"""
