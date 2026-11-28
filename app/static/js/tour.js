/* Passo a passo do primeiro acesso. Aparece uma vez; "Pular" ou o último passo encerram. */
(() => {
  const raiz = document.getElementById("tour-inicial");
  if (!raiz) return;
  const CHAVE = "finup_tour_visto";
  try {
    if (sessionStorage.getItem(CHAVE) === "1") return;
  } catch (_e) { /* segue */ }

  const visivel = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const dentro = r.width > 0 && r.height > 0 && r.right > 0 && r.left < window.innerWidth;
    return dentro ? el : null;
  };

  const PASSOS = [
    { titulo: "Bem-vindo ao FinUP!", texto: "Em poucos passos, mostramos como organizar suas finanças. Leva menos de um minuto." },
    { titulo: "1. Cadastre suas contas", texto: "Em Contas, cadastre onde está seu dinheiro: conta do banco, carteira ou poupança, com o saldo de hoje.", alvo: ".fx-side__nav a[href$='/contas']" },
    { titulo: "2. Registre o dia a dia", texto: "Toque em Lançamento (no celular, no botão +) para registrar receitas, despesas e transferências.", alvo: [".fx-top__novo", ".fab"] },
    { titulo: "3. Controle os cartões", texto: "Em Cartões, as compras no crédito ficam organizadas com parcelas e a fatura do mês.", alvo: ".fx-side__nav a[href$='/cartoes']" },
    { titulo: "4. Não perca vencimentos", texto: "Em Vencimentos, cadastre contas a pagar e a receber. O sino no topo avisa o que está atrasado.", alvo: ".fx-side__nav a[href$='/vencimentos']" },
    { titulo: "5. Acompanhe e planeje", texto: "No Início você vê o resumo do mês. Em Orçamento e Relatórios, planeje gastos e gere PDF ou Excel.", alvo: ".fx-side__nav a[href$='/relatorios']" },
    { titulo: "Tudo pronto!", texto: "Comece cadastrando sua primeira conta. Você pode rever tudo isso quando quiser no menu." },
  ];

  const passoEl = document.getElementById("tour-passo");
  const tituloEl = document.getElementById("tour-titulo");
  const textoEl = document.getElementById("tour-texto");
  const proximo = raiz.querySelector("[data-tour-proximo]");
  const pular = raiz.querySelector("[data-tour-pular]");
  const fundo = raiz.querySelector(".tour__fundo");
  const foco = document.createElement("div");
  foco.className = "tour__foco";
  foco.hidden = true;
  raiz.insertBefore(foco, fundo.nextSibling);
  let i = 0;
  let destacado = null;

  // "Holofote": uma moldura fixa sobre o item; a sombra dela escurece o resto da tela.
  const posicionarFoco = () => {
    if (!destacado) return;
    const r = destacado.getBoundingClientRect();
    const m = 6;
    Object.assign(foco.style, {
      top: `${r.top - m}px`, left: `${r.left - m}px`,
      width: `${r.width + m * 2}px`, height: `${r.height + m * 2}px`,
    });
  };

  const limparDestaque = () => {
    destacado = null;
    foco.hidden = true;
    fundo.hidden = false;
  };
  window.addEventListener("resize", posicionarFoco);

  const mostrar = () => {
    const p = PASSOS[i];
    passoEl.textContent = `${i + 1} de ${PASSOS.length}`;
    tituloEl.textContent = p.titulo;
    textoEl.textContent = p.texto;
    proximo.textContent = i === PASSOS.length - 1 ? "Começar" : "Próximo";
    pular.hidden = i === PASSOS.length - 1;
    limparDestaque();
    const alvos = [].concat(p.alvo || []);
    for (const sel of alvos) {
      const el = visivel(sel);
      if (el) { destacado = el; break; }
    }
    if (destacado) {
      posicionarFoco();
      foco.hidden = false;
      fundo.hidden = true;
    }
    proximo.focus();
  };

  const encerrar = () => {
    limparDestaque();
    raiz.hidden = true;
    document.removeEventListener("keydown", teclas);
    try { sessionStorage.setItem(CHAVE, "1"); } catch (_e) { /* segue */ }
    const token = document.querySelector("meta[name=csrf-token]")?.content || "";
    fetch(raiz.dataset.concluir, {
      method: "POST",
      headers: { "X-CSRFToken": token },
      credentials: "same-origin",
    }).catch(() => {});
  };

  const teclas = (ev) => {
    if (ev.key === "Escape") encerrar();
  };

  proximo.addEventListener("click", () => {
    if (i >= PASSOS.length - 1) return encerrar();
    i += 1;
    mostrar();
  });
  pular.addEventListener("click", encerrar);
  document.addEventListener("keydown", teclas);
  raiz.hidden = false;
  mostrar();
})();
