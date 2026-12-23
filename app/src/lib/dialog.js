/** Keeps Tab inside an open dialog: from its last control back to the first, and the other way round. */
export const keepTabInside = (e, dialog) => {
  if (e.key !== "Tab" || !dialog) return;
  const f = dialog.querySelectorAll('button:not([disabled]), summary, [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])');
  if (!f.length) return;
  const first = f[0], last = f[f.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
};
