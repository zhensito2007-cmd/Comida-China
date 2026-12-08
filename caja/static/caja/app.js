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
