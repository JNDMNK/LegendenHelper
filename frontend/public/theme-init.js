// Gewählte Ansicht (hell/dunkel) vor dem ersten Zeichnen setzen, damit nichts aufblitzt.
(function () {
  try {
    var t = localStorage.getItem("lh-theme");
    if (t === "light" || t === "dark") document.documentElement.setAttribute("data-theme", t);
  } catch (e) {}
})();
