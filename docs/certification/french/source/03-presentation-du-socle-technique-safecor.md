::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 3. Présentation du socle technique SAFECOR

SAFECOR est une architecture logicielle destinée à la création de produits de sécurité. Il fournit un socle robuste, fiable et sécurisé, permettant aux concepteurs de produits de se concentrer sur la création de valeur. L'objectif affiché du socle est le suivant : le concepteur de produit n'a pas à se préoccuper de la sécurité de la plateforme sous-jacente, tout en bénéficiant d'un niveau de sécurité élevé.

## 3.1 Architectures compatibles

Le socle ne prend en charge actuellement que l'architecture x86 64 bits. Le support de l'architecture ARM64 est en cours de développement (voir §9 « Limites et travaux en cours »).

## 3.2 Règles de conception (Design Rules)

L'architecture de SAFECOR est régie par un ensemble de règles de conception explicites, dont l'impact est évalué sur quatre axes : le maintien en condition opérationnelle (MCO), le maintien en condition de sécurité (MCS), la facilité d'intégration des composants métier, et la performance.

| Id | Règle | MCO | MCS | Intégration | Perf. |
| --- | --- | --- | --- | --- | --- |
| #1 | Utilisation de logiciels et bibliothèques du marché (COTS) | x | x |  |  |
| #2 | Utilisation de protocoles standards | x | x | x |  |
| #3 | Composants issus de canaux de diffusion reconnus (mainstream) | x | x |  |  |
| #4 | Utilisation de logiciels et bibliothèques légers |  |  |  | x |
| #5 | Utilisation de logiciels et bibliothèques robustes |  | x |  |  |
| #6 | Mise à disposition d'une API |  | x |  |  |
| #7 | Outils de débogage intégrés | x | x | x | x |
| #8 | Système sans état (« stateless ») |  | x |  |  |
| #9 | Gestion de configuration | x | x | x | x |
| #10 | Réduction systématique de la surface d'attaque | x | x |  |  |

### 3.2.1 Socle logiciel du marché

Le socle repose principalement sur Alpine Linux, Mosquitto, XOrg et Python.

- Alpine Linux apporte une empreinte mémoire et disque très réduite (bibliothèque système MUSL, Busybox, OpenRC), une compilation durcie par défaut (protection contre le stack-smashing, PIE, fortify source), un gestionnaire de paquets APK léger et rapide, une architecture modulaire, un démarrage rapide, et un modèle de mise à jour continue (rolling release).
- Mosquitto est le courtier de messages MQTT assurant la messagerie inter-applicative (voir §3.4 et §8).
- XOrg est le serveur d'affichage graphique utilisé pour restituer l'interface des composants métier.
- Python est le langage utilisé pour l'API et les contrôleurs, sans chaîne de compilation imposée.

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

### 3.2.2 Protocoles standards

La messagerie et les notifications reposent sur le protocole MQTT, mécanisme mature et largement documenté. Les composants métier communiquent entre eux, envoient des commandes à la plateforme et reçoivent des notifications par ce biais.

### 3.2.3 Canaux de diffusion reconnus

L'ensemble des logiciels utilisés provient des dépôts binaires officiels d'Alpine Linux (« main » et « community »), ce qui garantit la disponibilité rapide des correctifs de sécurité par simple mise à jour des paquets installés.

### 3.2.4 Robustesse et suivi des vulnérabilités

Le choix des composants tient compte de leur robustesse au regard des menaces potentielles. Le système de suivi des vulnérabilités (CVE) est utilisé pour confirmer ou remettre en cause le choix des composants critiques de la plateforme.

### 3.2.5 API et outillage de débogage

Une API est fournie pour faciliter l'intégration des composants métier et la création rapide de produits, par appel de fonction Python ou par envoi de message MQTT. Le socle offre également un mécanisme intégré de débogage (fonctions debug/warn/critical, etc.) dont les messages peuvent être capturés via un port série RS-232 lorsque le mode de débogage est activé (voir §8.3).

### 3.2.6 Système sans état (« stateless »)

Le caractère sans état du socle constitue sa garantie principale contre les atteintes à l'intégrité (voir §5). Le système est immunisé contre toute tentative de compromission persistante de son intégrité. En contrepartie, il ne fournit aucune fonctionnalité de stockage permanent, de base de données ou de reprise d'état antérieur : les composants métier doivent gérer eux-mêmes leur persistance, en particulier via un support de stockage externe.

### 3.2.7 Gestion de configuration

Le socle facilite la gestion de configuration matérielle et logicielle au moyen d'un fichier descriptif, « topology.json » (voir §7), qui permet notamment d'activer ou de désactiver l'interface graphique, l'usage des ports USB, la mémoire allouée à un composant métier, ou d'interdire l'usage d'un ou plusieurs périphériques PCI. Le gestionnaire de paquets APK permet par ailleurs de spécifier finement les paquets logiciels utilisés.
