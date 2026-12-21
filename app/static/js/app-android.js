/* Marca o navegador quando o FinUP é aberto pelo app Android (Google Play).
   O servidor usa a marca para não mostrar compra dentro do app. */
(function () {
  try {
    var PACOTE = "android-app://br.com.araujooficial.finup";
    var veioDoApp = (document.referrer || "").indexOf(PACOTE) === 0 ||
      /[?&]origem=android(&|$)/.test(window.location.search);
    if (veioDoApp && document.cookie.indexOf("finup_app=android") === -1) {
      document.cookie = "finup_app=android; path=/; max-age=31536000; SameSite=Lax" +
        (location.protocol === "https:" ? "; Secure" : "");
    }
  } catch (_erro) { /* sem marca, segue como site */ }
})();
