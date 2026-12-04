::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 1. Objet du document

Ce document présente l'architecture technique du produit SAPHIR, une station blanche dédiée à la décontamination de supports amovibles, en vue de sa présentation à une autorité d'homologation de sécurité.

SAPHIR est construit sur un socle technique générique nommé SAFECOR, dont l'objet est de fournir aux produits qui en héritent un environnement d'exécution intrinsèquement sécurisé (isolation forte des composants, rupture de protocole, absence de persistance), afin que la conception des produits puisse se concentrer sur la création de valeur plutôt que sur la sécurité de la plateforme elle-même.

Le document décrit donc successivement :

- le produit SAPHIR : son objectif fonctionnel, son périmètre et ses composants métier ;
- le socle SAFECOR : ses principes de conception, sa stratégie de sécurité et son architecture technique détaillée ;
- l'articulation entre SAPHIR et SAFECOR : comment les composants métier de SAPHIR s'appuient sur les mécanismes de sécurité du socle ;
- les éléments de durcissement, de gestion de configuration, de journalisation et de déploiement ;
- les prérequis matériels, la compatibilité et les limites connues du système.

Ce document s'adresse à l'autorité d'homologation ainsi qu'aux équipes chargées de l'analyse de risques et de l'évaluation de sécurité du produit.
