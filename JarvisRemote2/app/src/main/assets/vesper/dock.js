(function () {
  const items = [
    { id: 'home', label: 'Home', icon: '<svg viewBox="0 0 24 24"><path d="M4 11.2 12 5l8 6.2V20h-5v-5H9v5H4z"/></svg>' },
    { id: 'work', label: 'Work', icon: '<svg viewBox="0 0 24 24"><rect x="4" y="7" width="16" height="12" rx="3"/><path d="M9 7V5h6v2M4 12h16"/></svg>' },
    { id: 'voice', label: 'Voice', icon: '<svg viewBox="0 0 24 24"><path d="M12 4a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V7a3 3 0 0 0-3-3Z"/><path d="M6.5 11.5a5.5 5.5 0 0 0 11 0M12 17v3"/></svg>' }
  ];
  window.createVesperDock = function (node, onSelect) {
    items.forEach((item) => {
      const button = document.createElement('button');
      button.className = 'dock-item' + (item.id === 'home' ? ' active' : '');
      button.dataset.id = item.id;
      button.setAttribute('aria-label', item.label);
      button.innerHTML = item.icon + '<small>' + item.label + '</small>';
      button.addEventListener('click', () => {
        node.querySelectorAll('.dock-item').forEach((el) => el.classList.toggle('active', el === button));
        onSelect(item.id);
      });
      node.appendChild(button);
    });
  };
})();
