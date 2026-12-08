import { useEffect, useId, useRef, useState } from "react";
import { Pencil, X } from "lucide-react";
import { normalizeCardIdentifier, workflowCardIdentifiers } from "./workflowCardSelection";

const staleSelectionErrors = new Set(["selected_cards_changed", "selected_cards_unknown_keys"]);

function saveErrorText(error, marketplace, isAdding) {
  if (staleSelectionErrors.has(error.message)) {
    return isAdding
      ? "Состав кабинета изменился. Повторите добавление."
      : "Состав кабинета изменился. Обновите список и проверьте отмеченные карточки.";
  }
  if (error.message === "selected_cards_not_found") {
    const { missingIds = [], ambiguousIds = [] } = error.payload || {};
    return [
      missingIds.length ? `В магазине не найдены ${missingIds.join(", ")}.` : "",
      ambiguousIds.length ? `Номера ${ambiguousIds.join(", ")} подходят нескольким товарам.` : "",
      "Проверьте список для добавления и повторите сохранение.",
    ].filter(Boolean).join(" ");
  }
  const messages = {
    selected_cards_invalid: isAdding
      ? "Проверьте формат номеров или ссылок в списке для добавления."
      : "Проверьте отмеченные карточки и повторите удаление.",
    selected_cards_conflict: "Не удалось однозначно сопоставить карточку с товаром из магазина. Проверьте указанные номера.",
    selected_cards_limit: "Превышен лимит карточек. Сократите список для добавления.",
    selected_cards_unavailable: "Изменение состава недоступно для этого кабинета. Проверьте подключение и охват кабинета.",
    ozon_auth_error: "Ozon отклонил запрос. Проверьте ключ и права на чтение товаров.",
    ozon_check_rate_limited: "Обновление Ozon уже выполняется. Повторите сохранение чуть позже.",
    ozon_sync_timeout: "Ozon не успел вернуть карточки. Повторите сохранение.",
    ozon_sync_limit: "Размер магазина превышает лимит загрузки через Ozon. Состав кабинета сохранён в прежнем виде.",
    ozon_incomplete_response: "Ozon вернул неполные данные. Повторите сохранение.",
    ozon_response_too_large: "Ответ Ozon превышает лимит загрузки. Сократите список для добавления.",
    secret_storage_unavailable: "Хранилище ключей временно недоступно. Повторите сохранение позже.",
  };
  if (messages[error.message]) return messages[error.message];
  if (error.message === "wb_api_error") {
    if ([401, 403].includes(error.status)) return "WB отклонил запрос. Проверьте ключ и права на чтение карточек.";
    if (error.status === 504) return "WB не успел вернуть карточки. Повторите сохранение.";
    if (error.status !== 429) return "Не удалось получить карточки через WB API. Повторите сохранение.";
  }
  if (error.status === 401) return "Сессия истекла. Войдите заново и повторите сохранение.";
  if (error.status === 403) return "У вас нет права менять состав этого кабинета.";
  if (error.status === 429) return `${marketplace} ограничил загрузку. Повторите сохранение чуть позже.`;
  return "Не удалось сохранить состав карточек. Повторите попытку.";
}

function cardIdentifiersLabel(card, marketplace, key) {
  const raw = card.rawFields || {};
  if (marketplace === "WB") {
    const vendorCode = card.vendorCode || raw.vendorCode;
    return [`nmID ${card.nmID || raw.nmID || key}`, vendorCode && `Артикул ${vendorCode}`].filter(Boolean).join(" · ");
  }
  const sku = card.sku || raw.sku || (!card.productId && card.id);
  const offerId = card.offerId || raw.offer_id || card.vendorCode;
  const productId = card.productId || raw.productId;
  return [sku && `SKU ${sku}`, offerId && `Артикул ${offerId}`, productId && `Ozon ID ${productId}`].filter(Boolean).join(" · ") || key;
}

export default function SelectedCardsEditor({ disabled, ...props }) {
  const [open, setOpen] = useState(false);
  return <>
    <button className="btn" type="button" onClick={() => setOpen(true)} disabled={disabled}>
      <Pencil size={16} />Изменить состав
    </button>
    {open ? <SelectedCardsDialog {...props} onClose={() => setOpen(false)} /> : null}
  </>;
}

function SelectedCardsDialog({ portal, cards, marketplace, cardKey, apiRequest, onPortalUpdated, onNotice, onClose }) {
  const dialogRef = useRef(null);
  const addInputRef = useRef(null);
  const titleId = useId();
  const descriptionId = useId();
  const [mode, setMode] = useState("add");
  const [addText, setAddText] = useState("");
  const [removeKeys, setRemoveKeys] = useState(new Set());
  const [query, setQuery] = useState("");
  const [reloadedCards, setReloadedCards] = useState(null);
  const [request, setRequest] = useState("");
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState("");
  const busy = Boolean(request);
  const isAdding = mode === "add";
  const addIds = addText.trim();
  const hasInput = isAdding ? Boolean(addIds) : removeKeys.size > 0;
  const portalPath = `/api/portals/${encodeURIComponent(portal.id)}`;
  const currentCards = reloadedCards || cards || [];
  const normalizedQuery = normalizeCardIdentifier(query);
  const visibleCards = isAdding ? [] : currentCards.filter((card) => !normalizedQuery
    || normalizeCardIdentifier(card.title).includes(normalizedQuery)
    || [...workflowCardIdentifiers(card)].some((id) => id.includes(normalizedQuery)));

  useEffect(() => {
    const dialog = dialogRef.current;
    const previousFocus = document.activeElement;
    dialog.showModal();
    addInputRef.current?.focus();
    return () => {
      dialog.close();
      if (previousFocus?.isConnected) previousFocus.focus();
    };
  }, []);

  function switchMode(nextMode) {
    if (busy || nextMode === mode) return;
    setMode(nextMode);
    setError(null);
    setSuccess("");
  }

  function toggleRemoval(key) {
    setRemoveKeys((previous) => {
      const next = new Set(previous);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  async function reloadCards() {
    setRequest("refresh");
    setError(null);
    try {
      const payload = await apiRequest(`${portalPath}/cards`);
      const nextCards = payload.cards || [];
      const validKeys = new Set(nextCards.map(cardKey));
      setReloadedCards(nextCards);
      setRemoveKeys((previous) => new Set([...previous].filter((key) => validKeys.has(key))));
    } catch {
      setError({ text: "Не удалось обновить список карточек. Повторите попытку.", reload: true });
    } finally {
      setRequest("");
    }
  }

  async function submit(event) {
    event.preventDefault();
    if (busy || !hasInput || error?.reload) return;
    setRequest("save");
    setError(null);
    setSuccess("");
    try {
      const result = await apiRequest(`${portalPath}/selected-cards`, {
        method: "POST",
        body: JSON.stringify(isAdding ? { addIds } : { removeKeys: [...removeKeys] }),
      });
      onPortalUpdated?.(result.portal);
      setReloadedCards(result.portal.realCards);
      const format = (count) => Number(count || 0).toLocaleString("ru-RU");
      const message = isAdding
        ? (result.added ? `Добавлено ${format(result.added)}.` : "Указанные товары уже есть в кабинете.")
        : `Удалено ${format(result.removed)}.`;
      setSuccess(message);
      onNotice?.(message);
      if (isAdding) {
        setAddText("");
      } else {
        setRemoveKeys(new Set());
        setQuery("");
      }
    } catch (requestError) {
      setError({ text: saveErrorText(requestError, marketplace, isAdding), reload: !isAdding && staleSelectionErrors.has(requestError.message) });
    } finally {
      setRequest("");
    }
  }

  return (
    <dialog className="modal selected-cards-dialog" ref={dialogRef} aria-labelledby={titleId} aria-describedby={descriptionId} onCancel={(event) => {
      event.preventDefault();
      if (!busy) onClose();
    }}>
      <form onSubmit={submit} aria-busy={busy || undefined}>
        <div className="modal-head">
          <div>
            <h2 id={titleId}>Изменить состав карточек</h2>
            <p id={descriptionId}>Состав меняется только в OptiCards. Задачи, черновики и история сохраняются.</p>
          </div>
          <button className="icon-btn" type="button" aria-label="Закрыть окно" onClick={onClose} disabled={busy}><X size={18} /></button>
        </div>
        <div className="modal-body">
          <div className="selected-cards-modes" role="group" aria-label="Действие с товарами">
            <button type="button" className="btn" aria-pressed={isAdding} onClick={() => switchMode("add")} disabled={busy}>Добавить</button>
            <button type="button" className="btn" aria-pressed={!isAdding} onClick={() => switchMode("remove")} disabled={busy}>Удалить</button>
          </div>
          {isAdding ? (
            <label className="field-label">
              {marketplace === "WB" ? "Добавить из WB по nmID или ссылке на товар" : "Добавить из Ozon по SKU, Ozon ID или артикулу продавца (offer ID)"}
              <textarea ref={addInputRef} value={addText} onChange={(event) => setAddText(event.target.value)} placeholder="Вставьте список столбцом или через запятую" rows={3} disabled={busy} />
            </label>
          ) : (
            <fieldset className="selected-cards-removal" disabled={busy}>
              <legend>Удалить из кабинета</legend>
              {currentCards.length ? <>
                <label className="field-label">
                  Поиск по названию или номеру
                  <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} />
                </label>
                <p className="status-note" role="status">Отмечено {removeKeys.size}</p>
                {visibleCards.length ? <div className="selected-cards-list">
                  {visibleCards.map((card) => {
                    const key = cardKey(card);
                    return <label className="selected-cards-option" key={key}>
                      <input type="checkbox" checked={removeKeys.has(key)} onChange={() => toggleRemoval(key)} />
                      <span><strong>{card.title || "Карточка товара"}</strong><small>{cardIdentifiersLabel(card, marketplace, key)}</small></span>
                    </label>;
                  })}
                </div> : <p className="status-note">По этому запросу карточек нет.</p>}
              </> : <p className="status-note">В кабинете пока нет карточек.</p>}
            </fieldset>
          )}
          {success ? <p className="status-note" role="status">{success}</p> : null}
          {error ? <div className="form-error" role="alert">
            {error.text} {error.reload ? <button className="btn" type="button" onClick={reloadCards}>Обновить список</button> : null}
          </div> : null}
          {request === "refresh" ? <p className="status-note" role="status">Обновляем список карточек…</p> : null}
        </div>
        <div className="modal-actions">
          <button className="btn ghost" type="button" onClick={onClose} disabled={busy}>Закрыть</button>
          <button className={isAdding ? "btn primary" : "btn danger"} type="submit" disabled={busy || !hasInput || error?.reload}>
            {isAdding
              ? (request === "save" ? "Добавляем товары…" : "Добавить товары")
              : (request === "save" ? "Удаляем товары…" : "Удалить выбранные товары")}
          </button>
        </div>
      </form>
    </dialog>
  );
}
