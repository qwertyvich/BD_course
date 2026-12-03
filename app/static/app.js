// Небольшие улучшения форм. Покупки работают и без JavaScript.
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
