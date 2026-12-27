// Une page = un formulaire. Ce fichier gère les listes, l'envoi et les confirmations.
(function () {
  'use strict';

  // « Autre » dans une liste : on écrit la réponse en dessous.
  document.querySelectorAll('select[data-autre]').forEach(function (liste) {
    var texte = document.getElementById(liste.dataset.autre);
    var maj = function () {
      texte.hidden = liste.value !== '+';
      texte.disabled = texte.hidden || liste.disabled;
    };
    liste.addEventListener('change', function () { maj(); if (!texte.hidden) { texte.focus(); } });
    liste.maj = maj;
    maj();
  });

  var form = document.getElementById('formulaire');
  if (form) {
    var erreur = document.getElementById('erreur');
    var bouton = form.querySelector('button[type=submit]');
    var nouveau = !form.elements.id && !form.dataset.bureau;
    var nom = form.querySelector('[data-nom]');
    var modifie = false;
    var ouvert = Date.now();
    var MINUTE = 60 * 1000;

    // Plusieurs saisies à la suite : le nom reste choisi 3 minutes, pas plus (tablette partagée).
    if (nouveau && nom) {
      try {
        var garde = JSON.parse(sessionStorage.getItem('nom') || 'null');
        if (garde && Date.now() - garde.quand < 3 * MINUTE &&
            Array.prototype.some.call(nom.options || [], function (o) { return o.value === garde.nom; })) {
          nom.value = garde.nom;
        }
      } catch (e) { /* mémoire du navigateur bloquée : l'agent choisit son nom */ }
    }

    // Une réponse qui change les questions suivantes (registres des déchets).
    var majEtapes = function () {
      var choisie = form.querySelector('[name=etape]:checked');
      form.querySelectorAll('[data-pour]').forEach(function (bloc) {
        var visible = !!choisie && bloc.dataset.pour.split(' ').indexOf(choisie.value) !== -1;
        bloc.hidden = !visible;
        bloc.querySelectorAll('input, select, textarea').forEach(function (c) { c.disabled = !visible; });
        bloc.querySelectorAll('select[data-autre]').forEach(function (c) { c.maj(); });
      });
    };
    if (form.elements.etape) { majEtapes(); }

    // « Enregistré » parle de la saisie d'avant : il disparaît dès que la suivante commence.
    var suivante = function () {
      modifie = true;
      erreur.hidden = true;
      var fini = document.querySelector('.message.success');
      if (fini) { fini.style.visibility = 'hidden'; }  // garde sa place : la page ne saute pas sous le doigt
    };
    form.addEventListener('input', suivante);
    form.addEventListener('change', function (e) {
      modifie = true;
      if (e.target.name === 'etape') { majEtapes(); }
    });

    var montrer = function (texte, question) {
      erreur.textContent = texte;
      erreur.hidden = false;
      (question || bouton.parentNode).insertBefore(erreur, question ? null : bouton);
      erreur.scrollIntoView({ block: 'center' });
    };

    // La première question obligatoire sans réponse. Un champ « sauf » rempli en dispense.
    var manquante = function () {
      var sansReponse = function (q) {
        var sauf = q.dataset.sauf && document.getElementById(q.dataset.sauf);
        if (q.closest('[hidden]') || (sauf && sauf.value.trim())) { return false; }
        return !Array.prototype.some.call(q.querySelectorAll('input, select, textarea'), function (c) {
          if (c.disabled) { return false; }
          return c.type === 'checkbox' || c.type === 'radio' ? c.checked : c.value.trim() && c.value !== '+';
        });
      };
      return Array.prototype.filter.call(form.querySelectorAll('[data-requis]'), sansReponse)[0];
    };

    form.addEventListener('submit', function (e) {
      e.preventDefault();
      suivante();
      var question = manquante();
      if (question) { montrer('Répondez à cette question.', question); return; }
      var champs = new FormData(form);
      var donnees = Object.fromEntries(champs);
      form.querySelectorAll('[data-liste]:not(:disabled)').forEach(function (c) { donnees[c.name] = champs.getAll(c.name); });
      delete donnees.csrfmiddlewaretoken;
      if (nouveau && nom && !nom.disabled) {
        try { sessionStorage.setItem('nom', JSON.stringify({ nom: donnees[nom.name], quand: Date.now() })); } catch (e2) { /* sans gravité */ }
      }
      var texte = bouton.textContent;
      bouton.disabled = true;
      bouton.textContent = 'Un instant…';
      erreur.hidden = true;

      fetch(form.dataset.url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': champs.get('csrfmiddlewaretoken') },
        body: JSON.stringify(donnees)
      }).then(function (r) {
        var json = (r.headers.get('Content-Type') || '').indexOf('application/json') === 0;
        if (r.redirected || !json) { throw new Error('session'); }
        return r.json();
      }).then(function (rep) {
        if (!rep.ok) { throw new Error('message:' + rep.message); }
        modifie = false;
        window.location.replace(rep.retour);
      }).catch(function (err) {
        bouton.disabled = false;
        bouton.textContent = texte;
        if (err.message.indexOf('message:') === 0) {
          montrer(err.message.slice(8));
        } else if (err.message === 'session') {
          montrer('Pas enregistré. Appelez la responsable.');
        } else {
          montrer('Pas enregistré. Vérifiez le Wi-Fi, puis appuyez encore sur « Enregistrer ».');
        }
      });
    });

    // Tablette partagée : un formulaire neuf et vide se remet à jour au réveil de l'écran.
    // Pas de rechargement régulier : il empêcherait la base gratuite de se mettre en veille.
    if (nouveau) {
      document.addEventListener('visibilitychange', function () {
        if (!document.hidden && !modifie && Date.now() - ouvert > 5 * MINUTE) { window.location.reload(); }
      });
      window.addEventListener('pageshow', function (e) { if (e.persisted) { window.location.reload(); } });
    }
  }

  // Une question avant de supprimer.
  document.addEventListener('submit', function (e) {
    var question = e.target.dataset.question;
    if (question && !window.confirm(question)) { e.preventDefault(); }
  });
  document.addEventListener('click', function (e) {
    if (e.target.closest('[data-imprimer]')) { window.print(); }
  });
})();
