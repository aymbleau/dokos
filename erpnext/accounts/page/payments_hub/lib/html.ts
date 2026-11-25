const ALLOWED = new Set(["B", "STRONG", "EM", "I", "BR", "UL", "OL", "LI", "SPAN"]);

/**
 * The checks come from the server as HTML (`frappe.bold` around names, which does not
 * escape them). Keep the few formatting tags, drop every attribute and any other element,
 * so a supplier called `<img onerror=…>` renders as text.
 */
export function safeHtml(html: string | null | undefined): string {
  if (!html) return "";
  const source = new DOMParser().parseFromString(`<div>${html}</div>`, "text/html").body.firstElementChild;
  if (!source) return "";
  const out = document.createElement("div");
  const copy = (from: Node, to: Node) => {
    from.childNodes.forEach((node) => {
      if (node.nodeType === Node.TEXT_NODE) {
        to.appendChild(document.createTextNode(node.textContent || ""));
      } else if (node.nodeType === Node.ELEMENT_NODE) {
        const element = node as Element;
        if (ALLOWED.has(element.tagName)) {
          const clean = document.createElement(element.tagName.toLowerCase());
          copy(element, clean);
          to.appendChild(clean);
        } else {
          copy(element, to);
        }
      }
    });
  };
  copy(source, out);
  return out.innerHTML;
}
