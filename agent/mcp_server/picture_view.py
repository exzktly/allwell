"""The picture of a tool's answer shown in the chat itself, by clients that have *MCP Apps* (``io.modelcontextprotocol/ui``).

The tools that draw name :data:`URI`; such a client puts the page in a frame under the call and posts it the answer. A client
without it ignores the name, and one that names it and shows nothing loses nothing: the answer has the picture and its files
(``agent/pictures.py``) all the same. The page loads nothing from anywhere and asks for nothing.
"""

from __future__ import annotations

from mcp.server.apps import Apps

URI = "ui://allwell/picture-1.html"
META = {"ui": {"resourceUri": URI}}


def meta_of(tool) -> dict | None:
    """What names the page on *tool*, for one whose answer has a picture."""
    draws = "PictureAnswer" in str(tool.__annotations__["return"]) or tool.__name__ == "try_segmentation"
    return META if draws else None


PAGE = """<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0;background:transparent;font:13px system-ui,sans-serif}img{display:block;max-width:100%;height:auto;margin:0 0 8px}</style>
</head><body><div id="shown"></div><script>
const shown = document.getElementById("shown");
const post = m => parent.postMessage({jsonrpc: "2.0", ...m}, "*");
const size = () => post({method: "ui/notifications/size-changed",
  params: {width: Math.ceil(document.documentElement.scrollWidth), height: Math.max(1, Math.ceil(shown.getBoundingClientRect().height))}});
addEventListener("message", event => {
  const m = event.data;
  if (event.source !== parent || !m || m.jsonrpc !== "2.0") return;
  if (m.id === 1 && !m.method) { post({method: "ui/notifications/initialized", params: {}}); size(); return; }
  if (m.method === "ui/notifications/tool-result") {
    shown.replaceChildren(...((m.params && m.params.content) || [])
      .filter(c => c.type === "image" && /^image\\/(png|jpeg)$/.test(c.mimeType)).map(c => {
        const img = document.createElement("img");
        img.onload = size;
        img.src = "data:" + c.mimeType + ";base64," + c.data;
        return img;
      }));
    size();
  } else if (m.method && m.id !== undefined) post({id: m.id, result: {}});
});
addEventListener("resize", size);
post({id: 1, method: "ui/initialize", params: {protocolVersion: "2026-01-26", appInfo: {name: "allwell-picture", version: "1"},
  appCapabilities: {availableDisplayModes: ["inline"]}, clientInfo: {name: "allwell-picture", version: "1"}, capabilities: {}}});
</script></body></html>
"""


def extension() -> Apps:
    apps = Apps()
    apps.add_html_resource(URI, PAGE, name="picture", description="Shows the pictures of an answer in the chat.")
    return apps
