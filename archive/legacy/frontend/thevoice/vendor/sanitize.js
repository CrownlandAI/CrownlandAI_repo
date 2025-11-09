// Minimal local sanitizer shim to avoid CDN dependency.
// If DOMPurify is available, this file does nothing.
// Otherwise, it defines a very conservative escape-based sanitizer.
(function(){
  if (window.DOMPurify && typeof window.DOMPurify.sanitize === 'function') {
    return; // already present
  }
  function escapeHTML(input){
    const div = document.createElement('div');
    div.textContent = String(input == null ? '' : input);
    return div.innerHTML;
  }
  window.DOMPurify = {
    sanitize: function (dirty) {
      // Conservative: escape everything to plain text; callers can render paragraphs later
      return escapeHTML(dirty);
    }
  };
})();

