::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 10. Déploiement et infrastructure de support

## 10.1 Modes de provisionnement

Un poste peut être provisionné de trois façons : installation manuelle pas à pas depuis une clé USB Alpine Linux standard, création automatisée d'une image ISO produit embarquant l'application (procédé officiel de fabrication d'un produit amorçable, utilisé par exemple pour l'application de diagnostic), ou démarrage réseau (PXE).

Dans tous les cas, le poste installe Alpine Linux, ajoute les dépôts binaires (« community », dépôt du socle SAFECOR et dépôts spécifiques au produit), installe l'hyperviseur XEN, puis installe le produit lui-même (paquet principal et ses dépendances).

## 10.2 Séquence de démarrage

Après mise sous tension, le chargeur d'amorçage local ou PXE est exécuté, le noyau XEN puis le noyau Linux sont chargés, l'initramfs démarre le processus « init ». OpenRC exécute ensuite successivement les niveaux d'exécution « sysinit » (détection matérielle), « boot » (démarrage d'AppArmor, du syslogger, configuration système, chargement des modules matériels) puis « default » (démarrage de XEN, de libvirt, application des mesures de sécurité, démarrage conditionnel de la console série de débogage, démarrage du serveur X, affichage de l'écran d'accueil du produit, démarrage du courtier MQTT et du gestionnaire de tunnels).

La séquence d'initialisation propre à SAFECOR prend ensuite le relais : téléchargement le cas échéant des paquets Alpine et du produit dans le dépôt local, génération de la clé PGP locale, signature du dépôt local, démarrage du démon Dom0 de SAFECOR, puis démarrage de l'orchestrateur qui crée les configurations des domaines, démarre les domaines, identifie et rattache les périphériques USB à sys-usb, crée les canaux de communication (messages, journaux, entrées) pour chaque domaine, installe les paquets SAFECOR dans les domaines pilotes, démarre le contrôleur sys-usb (supervision clavier/souris/tactile), installe une règle de détection des périphériques de stockage USB, et démarre les domaines.

## 10.3 Infrastructure réseau de support

Selon le contexte (connexion à Internet, miroir local, démarrage réseau), différents services d'infrastructure peuvent être nécessaires :

| Cas d'usage | DHCP | TFTP | NFS | HTTP | Admin. |
| --- | --- | --- | --- | --- | --- |
| Démarrage réseau (PXE) | Oui | Oui | Oui (1) | Non (2) | Oui |
| Démarrage USB / embarqué | Non | Non | Non (2) | Non | Oui |
| Miroir local | Non | Non | Non | Oui | Oui |
| Hors ligne (sans Internet) | Non | Non | Non | Oui | Oui |

(1) Uniquement si les configurations utilisateur ou matérielles spécifiques sont gérées de façon centralisée. (2) Uniquement pour les paquets propres au produit.

## 10.4 Composants de l'infrastructure commune (exemple)

| Service | Adresse IPv4 (exemple) | Rôle |
| --- | --- | --- |
| DHCP | 192.168.10.1 | Serveur DHCP pour l'amorçage PXE. |
| TFTP | 192.168.10.1 | Serveur TFTP pour l'amorçage PXE. |
| HTTP | 192.168.10.2 | Sert les configurations du système (apkovl). |
| NFS | 192.168.10.2 | Permet à l'intégrateur de stocker/modifier les configurations des postes. |
| Dépôts (REPOSITORIES) | 192.168.10.3 | Serveur HTTP servant les paquets Alpine (APK). |
| Admin | 192.168.10.250 | Poste d'administration permettant d'installer et configurer l'infrastructure de déploiement. |

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

L'infrastructure peut être déployée à des fins de développement et de test via Docker Compose (profils « network_boot », « local_mirror », « offline »), ou en exploitation via un déploiement assisté Ansible. Dans ce dernier cas, un compte dédié au déploiement (par exemple « ansible ») doit être créé, disposant temporairement des droits nécessaires, puis impérativement désactivé à l'issue du déploiement.

Les miroirs locaux (Alpine et produit) doivent être maintenus à jour aussi fréquemment que possible (quotidiennement à hebdomadairement) afin de bénéficier des correctifs de sécurité et d'anomalies ; des scripts de synchronisation sont fournis à cet effet.

## 10.5 Construction des paquets et image ISO d’installation

L’image ISO d’installation est construite automatiquement par un agent Github. La construction de l’image ISO est précédée par la construction des paquets Alpine du projet.

La traçabilité des paquets est assurée de la façon suivante :

- Chaque paquet Alpine (projets Safecor et Saphir avec leur propre clé) est signé avec une clé privée dont il n’existe que deux copies :
  - L’originale sur une clé USB chiffrée Integral AES 256 bit Crypto FIPS 197 conservée dans un coffre fort. Cette clé est utilisée pour les paquets créés manuellement par le mainteneur.
  - La copie stockée dans les secrets de Github. Cette clé est utilisée pour les paquets créés automatiquement par Github.
- La clé publique est stockée dans l’image ISO et installée sur la station blanche lors de son déploiement.
- Lors du démarrage et de l’installation du système en mémoire, l’authenticité des paquets est vérifiée grâce à la clé publique du dépôt.

Une fois l’image ISO générée, un hash de 256 bit est calculé et mis à disposition au même endroit que l’image ISO. Ainsi il est possible de vérifier l’intégrité du fichier après son téléchargement et avant son utilisation si le fichier ISO est stocké ailleurs entre temps.

## 10.6 Installation et mise à jour par image ISO

Cette opération peut être réalisée sur un poste NP ou DR. Le poste doit disposer d’un utilitaire permettant de créer des disques USB bootables (comme *Rufus* sous Windows ou *dd* sous Unix).

Le processus d’installation et de mise à jour se déroule de la façon suivante :

- Téléchargement de l’image ISO depuis de dépôt officiel ou local.

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

- Vérification de son intégrité par calcul et comparaison du hash.
- Création d’une clé USB d’installation à partir de l’image ISO (le poste doit avoir le logiciel idoine installé, par exemple *Rufus*).
- Démarrage de la station blanche à partir de la clé USB.
