name: Bug Report
description: Signaler un bug dans Phénix Voice
title: "[Bug] "
labels: ["bug"]
body:
  - type: textarea
    id: description
    attributes:
      label: Description du bug
      description: Qu'est-ce qui se passe ? Qu'est-ce que vous attendiez ?
    validations:
      required: true
  - type: textarea
    id: steps
    attributes:
      label: Étapes pour reproduire
      description: Décrivez précisément comment reproduire le comportement.
    validations:
      required: true
  - type: textarea
    id: expected
    attributes:
      label: Comportement attendu
      description: Que devrait-il se passer à la place ?
    validations:
      required: true
  - type: textarea
    id: environment
    attributes:
      label: Environnement
      description: Windows version, Python version, matériel (GPU, mic), etc.
  - type: checkboxes
    id: no-just-pdf
    attributes:
      label: Vérifications
      options:
        - label: "J'ai cherché dans les issues existantes sans trouvé ce bug."
        - label: "Le bug n'est pas lié à ma configuration personnelle uniquement."
