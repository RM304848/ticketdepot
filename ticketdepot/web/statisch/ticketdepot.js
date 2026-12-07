// Copy buttons on the claim page (/fahrt/{id}/antrag). Without JavaScript the buttons stay
// hidden and the values are plain text to select.
"use strict";

async function kopieren(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const feld = document.createElement("textarea");
    feld.value = text;
    feld.style.position = "fixed";
    feld.style.opacity = "0";
    document.body.append(feld);
    feld.select();
    const ok = document.execCommand("copy");
    feld.remove();
    return ok;
  }
}

function melden(text) {
  const status = document.querySelector("[data-kopiert]");
  if (status) status.textContent = text;
}

document.addEventListener("DOMContentLoaded", () => {
  for (const knopf of document.querySelectorAll("[data-kopieren]")) {
    const text = knopf.textContent;
    knopf.hidden = false;
    knopf.addEventListener("click", async () => {
      if (!(await kopieren(knopf.dataset.kopieren))) return;
      knopf.textContent = "Kopiert";
      melden("In die Zwischenablage kopiert.");
      setTimeout(() => (knopf.textContent = text), 1500);
    });
  }

  // bahn.de asks for the order number first: it is in the clipboard when the tab opens.
  let beiBahn = false;
  for (const link of document.querySelectorAll("[data-kopieren-beim-oeffnen]")) {
    link.addEventListener("click", async () => {
      beiBahn = true;
      const nummer = link.dataset.kopierenBeimOeffnen;
      if (await kopieren(nummer)) melden(`Auftragsnummer ${nummer} ist in der Zwischenablage.`);
    });
  }
  window.addEventListener("focus", () => {
    const frage = document.querySelector("[data-zurueck]");
    if (beiBahn && frage) frage.hidden = false;
  });
});
