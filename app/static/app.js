// Небольшие улучшения форм. Покупки работают и без JavaScript.
let cartQueue = Promise.resolve();
let cartPending = 0;
let cartFeedbackTimer;

function cartFeedback(message, failed = false) {
  const notice = document.getElementById('cart-feedback');
  clearTimeout(cartFeedbackTimer);
  notice.textContent = message;
  notice.dataset.failed = String(failed);
  notice.hidden = false;
  cartFeedbackTimer = setTimeout(() => { notice.hidden = true; }, failed ? 7000 : 2500);
}

document.addEventListener('submit', event => {
  const form = event.target;
  if (!form.matches('[data-cart-add]')) return;
  event.preventDefault();
  if (form.dataset.pending) return;
  const data = new FormData(form);
  const button = form.querySelector('button');
  form.dataset.pending = 'true';
  form.setAttribute('aria-busy', 'true');
  button.disabled = true;
  cartPending += 1;

  // Cookie содержит всю корзину: следующий запрос отправляем после ответа предыдущего.
  cartQueue = cartQueue.then(async () => {
    try {
      const response = await fetch(form.action, {
        method: 'POST', body: data, credentials: 'same-origin',
        headers: {'Accept': 'application/json'}
      });
      const result = await response.json();
      if (!response.ok) {
        cartFeedback(result.message || 'Не удалось добавить товар.', true);
        return;
      }
      if (!Number.isInteger(result.cart_count)) throw new Error('Invalid cart response');
      const link = document.querySelector('[data-cart-link]');
      let badge = link.querySelector('b');
      if (!badge) { badge = document.createElement('b'); link.append(badge); }
      badge.textContent = result.cart_count;
      link.setAttribute('aria-label', `Корзина, ${result.cart_count} товаров`);
      cartFeedback(result.message);
    } catch {
      cartFeedback('Не удалось получить ответ. Проверьте корзину перед повтором.', true);
    } finally {
      cartPending -= 1;
      delete form.dataset.pending;
      form.removeAttribute('aria-busy');
      button.disabled = false;
    }
  });
});

document.addEventListener('click', event => {
  const link = event.target.closest('[data-cart-link]');
  if (!link || !cartPending || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  cartQueue.then(() => { location.href = link.href; });
});

document.addEventListener('change', event => {
  if (event.target.matches('[data-autosubmit]')) event.target.form.requestSubmit();
});
document.addEventListener('click', async event => {
  const button = event.target.closest('[data-copy]');
  if (!button) return;
  const value = document.getElementById(button.dataset.copy)?.textContent;
  if (!value) return;
  try {
    await navigator.clipboard.writeText(value.replaceAll(' ', '').trim());
    const old = button.getAttribute('aria-label');
    button.setAttribute('aria-label', 'Скопировано');
    button.title = 'Скопировано';
    button.innerHTML = '<svg class="icon" aria-hidden="true"><use href="/static/icons.svg#check"></use></svg>';
    setTimeout(() => { button.setAttribute('aria-label', old); button.title = old; }, 2500);
  } catch {
    const selection = getSelection();
    const range = document.createRange();
    range.selectNodeContents(document.getElementById(button.dataset.copy));
    selection.removeAllRanges(); selection.addRange(range);
  }
});
function openAnchor() {
  const target = document.getElementById(location.hash.slice(1));
  if (target instanceof HTMLDetailsElement) { target.open = true; target.scrollIntoView({block:'start'}); }
}
window.addEventListener('hashchange', openAnchor);
openAnchor();
