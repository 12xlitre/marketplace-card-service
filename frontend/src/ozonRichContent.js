const richContentLabel = /^(?:rich|рич)[\s\p{Pd}_]*(?:content|контент)(?:[\s\p{Pd}_]*json)?$/iu;

function parseRichDocument(value) {
  if (typeof value !== "string") return value;
  if (!value.trimStart().startsWith("{")) return null;
  try {
    return JSON.parse(value);
  } catch {
    return null;
  }
}

function ozonMediaUrl(value) {
  if (typeof value !== "string") return "";
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.hostname === "ir.ozone.ru"
      && !url.username && !url.password && !url.port ? url.href : "";
  } catch {
    return "";
  }
}

export function readOzonRichContent(label, value) {
  const values = Array.isArray(value) ? value : [value];
  const sourceValues = values.map((entry) => entry?.value ?? entry);
  const documents = sourceValues.map(parseRichDocument);
  const richDocuments = documents.filter((document) => document?.version != null && Array.isArray(document.content)
    && document.content.some((widget) => typeof widget?.widgetName === "string"));
  const namedRichContent = typeof label === "string" && richContentLabel.test(label.trim());
  if (!richDocuments.length && !namedRichContent) return null;

  const showcases = richDocuments.filter((document) => document.version === 0.3 || document.version === "0.3")
    .flatMap((document) => document.content.filter((widget) => widget?.widgetName === "raShowcase"));
  const images = showcases.flatMap((widget) => (Array.isArray(widget.blocks) ? widget.blocks : []).flatMap((block) => {
    const img = block?.img;
    const desktop = ozonMediaUrl(img?.src);
    const mobile = ozonMediaUrl(img?.srcMobile);
    if (!desktop && !mobile) return [];
    return [{ src: desktop || mobile, mobile, alt: typeof img.alt === "string" ? img.alt.trim() : "" }];
  }));

  const source = sourceValues.length === 1 ? documents[0] ?? sourceValues[0] : sourceValues;
  const sourceText = source == null || !sourceValues.length ? "" : typeof source === "string" ? source : JSON.stringify(source, null, 2);
  return { images, source: sourceText };
}
