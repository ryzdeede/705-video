/* Petits conforts d'interface. Le site fonctionne entièrement sans ce script :
   il n'ajoute qu'une confirmation avant suppression et un bouton d'ajout de ligne.
   Aucun script n'est écrit dans les pages elles-mêmes (la politique de sécurité
   du contenu l'interdit), tout est ici. */

// Formulaires marqués data-confirmer="question" : demander avant d'envoyer.
document.querySelectorAll("form[data-confirmer]").forEach(function (formulaire) {
  formulaire.addEventListener("submit", function (evenement) {
    if (!window.confirm(formulaire.dataset.confirmer)) {
      evenement.preventDefault();
    }
  });
});

// Formulaire de film : ajouter une ligne « acteur ».
var bouton = document.getElementById("ajouter-acteur");
var modele = document.getElementById("modele-acteur");
var liste = document.getElementById("acteurs");
if (bouton && modele && liste) {
  bouton.hidden = false;
  bouton.addEventListener("click", function () {
    liste.appendChild(modele.content.cloneNode(true));
    liste.lastElementChild.querySelector("input").focus();
  });
}
