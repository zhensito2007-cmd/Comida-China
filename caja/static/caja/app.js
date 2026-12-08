// Menú lateral en celular
const cuerpo = document.body;
document.getElementById("abrir-menu")?.addEventListener("click", () => cuerpo.classList.add("menu-abierto"));
document.getElementById("velo")?.addEventListener("click", () => cuerpo.classList.remove("menu-abierto"));

// Avisos: desaparecen solos
document.querySelectorAll(".aviso").forEach(a => setTimeout(() => a.remove(), 6000));

// Ventana de confirmación reutilizable: confirmar("texto", () => accion(), {titulo, boton, peligro})
window.confirmar = (texto, alAceptar, {titulo = "¿Confirmar?", boton = "Confirmar", peligro = true} = {}) => {
  const d = document.getElementById("confirmar");
  d.querySelector("h3").textContent = titulo;
  d.querySelector("p").textContent = texto;
  const ok = d.querySelector("[data-ok]");
  ok.textContent = boton;
  ok.className = "btn " + (peligro ? "btn-peligro-solido" : "btn-primario");
  ok.onclick = () => { d.close(); alAceptar(); };
  d.showModal();
};

// Cualquier formulario con data-confirm="..." pide confirmación antes de enviarse
document.addEventListener("submit", e => {
  const f = e.target;
  if (!f.dataset.confirm) return;
  e.preventDefault();
  confirmar(f.dataset.confirm, () => { f.removeAttribute("data-confirm"); f.submit(); },
            {titulo: f.dataset.titulo || "¿Confirmar?", boton: f.dataset.boton || "Confirmar"});
});

// Formularios en ventana modal: <button data-modal="/url/"> carga el formulario; al guardar recarga la página
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-modal]");
  if (!b) return;
  e.preventDefault();
  const d = document.getElementById("modal-form");
  const r = await fetch(b.dataset.modal, {headers: {"X-Requested-With": "fetch"}});
  if (!r.ok) { alert("No se pudo abrir el formulario."); return; }
  d.innerHTML = await r.text();
  d.showModal();
  d.querySelector("input:not([type=hidden]):not([type=checkbox]),textarea")?.focus();
});
document.addEventListener("submit", async e => {
  const f = e.target;
  if (!f.closest("#modal-form")) return;
  e.preventDefault();
  const r = await fetch(f.action, {method: "POST", body: new FormData(f), headers: {"X-Requested-With": "fetch"}});
  if ((r.headers.get("content-type") || "").includes("json")) location.reload();
  else f.closest("dialog").innerHTML = await r.text();   // vuelve a mostrar el formulario con sus errores
});
