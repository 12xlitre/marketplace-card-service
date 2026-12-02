export const workflowCardKey = card => String(card.cardKey || card.nmID || card.sku || card.id || '');
export const normalizeCardIdentifier = value => String(value ?? '').normalize('NFKC').trim().toLocaleLowerCase('ru');

export function workflowCardIdentifiers(card) {
  const fields = ['cardKey', 'nmID', 'nmId', 'sku', 'id', 'vendorCode', 'supplierArticle', 'offerId', 'offer_id', 'productId', 'product_id'];
  const raw = card.rawFields || {};
  const values = [card, raw].flatMap(source => fields.map(field => source[field]));
  if (Array.isArray(card.skus)) values.push(...card.skus);
  for (const rows of [raw.sources, raw.stocks?.stocks]) {
    if (Array.isArray(rows)) values.push(...rows.map(row => row?.sku));
  }
  return new Set(values.map(normalizeCardIdentifier).filter(Boolean));
}

export function matchWorkflowCards(cards, text, keyOf = workflowCardKey) {
  const entries = String(text).split(/[\n\r\t,;]+/).map(value => value.trim()).filter(Boolean);
  if (!entries.length) return {tokens: [], cardKeys: [], missing: [], ambiguous: []};
  const identifiers = entries.flatMap(value => /^\d+( +\d+)+$/.test(value) ? value.split(/ +/) : value);
  const tokens = [...new Map(identifiers.map(value => [normalizeCardIdentifier(value), value])).values()];
  const index = new Map();
  for (const card of cards) {
    const key = keyOf(card);
    if (!key) continue;
    for (const alias of workflowCardIdentifiers(card)) {
      if (!index.has(alias)) index.set(alias, new Set());
      index.get(alias).add(key);
    }
  }
  const matched = new Set(), missing = [], ambiguous = [];
  for (const token of tokens) {
    const keys = index.get(normalizeCardIdentifier(token));
    if (!keys?.size) missing.push(token);
    else if (keys.size > 1) ambiguous.push(token);
    else matched.add([...keys][0]);
  }
  return {tokens, cardKeys: [...matched], missing, ambiguous};
}

export function cardSelectionIssues({missingIds = [], ambiguousIds = []} = {}) {
  const preview = ids => ids.length > 12 ? `${ids.slice(0, 12).join(', ')} и ещё ${ids.length - 12}` : ids.join(', ');
  return [
    missingIds.length ? `В списке кабинета не найдены ${preview(missingIds)}.` : '',
    ambiguousIds.length ? `У нескольких карточек совпадают номера ${preview(ambiguousIds)}.` : '',
  ].filter(Boolean).join(' ');
}

export function cardSelectionSummary(label, count, selection = {}) {
  const total = selection?.requestedCount;
  const forms = {one: 'карточка', few: 'карточки', many: 'карточек'};
  const quantity = total && count < total ? `${count} из ${total} карточек`
    : `${count} ${forms[new Intl.PluralRules('ru').select(count)] || forms.many}`;
  const issues = cardSelectionIssues(selection || {});
  return `${label} ${quantity}.${issues ? ` ${issues}` : ''}`;
}
