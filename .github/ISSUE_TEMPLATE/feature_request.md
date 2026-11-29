name: Feature Request
description: Proposer une nouvelle fonctionnalité pour Phénix Voice
title: "[Feature] "
labels: ["enhancement"]
body:
  - type: textarea
    id: summary
    attributes:
      label: Résumé
      description: Qu'est-ce que vous proposez ?
    validations:
      required: true
  - type: textarea
    id: motivation
    attributes:
      label: Contexte / Motivation
      description: Pourquoi cette fonctionnalité est-elle utile ? Quel problème résout-elle ?
    validations:
      required: true
  - type: textarea
    id: proposal
    attributes:
      label: Proposition technique (optionnelle)
      description: Comment l'implémenter ? Quelles classes/modules impactés ?
    validations:
      required: false
  - type: checkboxes
    id: no-just-pdf
    attributes:
      label: Vérifications
      options:
        - label: "J'ai cherché dans les issues existantes sans trouver cette fonctionnalité."
        - label: "Je n'ai pas demandé récemment d'autres fonctionnalités identiques."
