(function () {
  var sidebar = document.getElementById("sidebar");
  var toggle = document.getElementById("navToggle");
  if (toggle && sidebar) {
    toggle.addEventListener("click", function () {
      sidebar.classList.toggle("open");
    });
    sidebar.addEventListener("click", function (e) {
      if (e.target.tagName === "A") sidebar.classList.remove("open");
    });
  }

  var langMenu = document.querySelector("details.lang-menu");
  if (langMenu) {
    document.addEventListener("click", function (e) {
      if (langMenu.open && !langMenu.contains(e.target)) langMenu.open = false;
    });
  }

  var hints = {
    zh: "点击任意处或按 Esc 关闭",
    en: "Click anywhere or press Esc to close",
    ar: "انقر في أي مكان أو اضغط Esc للإغلاق",
    de: "Klicken Sie irgendwo oder drücken Sie Esc zum Schließen",
    fr: "Cliquez n'importe où ou appuyez sur Échap pour fermer",
    es: "Haz clic en cualquier lugar o pulsa Esc para cerrar"
  };
  var lang = (document.documentElement.lang || "zh").split("-")[0];

  var box = document.getElementById("lightbox");
  if (!box) {
    box = document.createElement("div");
    box.id = "lightbox";
    box.className = "lightbox";
    box.innerHTML = '<img alt=""><span class="hint"></span>';
    box.querySelector(".hint").textContent = hints[lang] || hints.zh;
    document.body.appendChild(box);
    box.addEventListener("click", function () {
      box.classList.remove("open");
      box.querySelector("img").removeAttribute("src");
    });
  }
  var boxImg = box.querySelector("img");
  document.addEventListener("click", function (e) {
    var img = e.target;
    if (img && img.tagName === "IMG" && img.closest("figure.shot")) {
      boxImg.src = img.currentSrc || img.src;
      boxImg.alt = img.alt || "";
      box.classList.add("open");
    }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") box.classList.remove("open");
  });
})();
