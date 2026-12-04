::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

# 5. Architecture technique détaillée du socle SAFECOR

## 5.1 Vue d'ensemble

Un produit est composé d'un ou plusieurs domaines utilisateurs (machines virtuelles), chacun disposant de son propre module applicatif. Les modules sont conçus selon leur niveau de confiance : tout module manipulant des données externes (communication avec une clé USB ou le réseau, par exemple) est considéré comme non fiable et doit être isolé des modules qui ne manipulent que des commandes et des interfaces utilisateur.

Un domaine est une machine virtuelle volatile, créée au démarrage : une Alpine Linux y est installée, ainsi que le paquet applicatif et ses dépendances, conformément au fichier de topologie (voir §8).

![Figure 1 — Vue d'ensemble de l'architecture du socle SAFECOR](images/figure-1-vue-d-ensemble-de-l-architecture-du-socle-safecor.png)

Les Domaines créés utilisent la technologie HVM qui assurer une meilleure isolation avec le reste du système en émulant tous les périphériques utilisés en son sein.

La stratégie de « rupture de protocole » (voir §4.2) est appliquée de façon systématique afin de réduire la surface d'attaque. La plupart des périphériques PCI physiques sont considérés comme dangereux, car susceptibles d'introduire des menaces dans le système ; ils sont pour cette raison capturés par des machines virtuelles dédiées :

- sys-usb capture l'ensemble des bus PCI impliqués dans l'USB ;
- sys-net capture l'ensemble des bus PCI impliqués dans la mise en réseau (cartes réseau).

Cette capture est réalisée par la fonctionnalité de PCI passthrough fournie par l'hyperviseur XEN. 

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

L'activation d'IOMMU (VT-d chez Intel, AMD-Vi chez AMD) est impérative pour garantir une bonne isolation mémoire et matérielle.

L'affichage vidéo et la carte graphique sont capturés par le Domain0 ; les domaines n'y accèdent jamais directement.

![Figure 2 — Architecture détaillée du socle SAFECOR](images/figure-2-architecture-detaillee-du-socle-safecor.png)

## 5.2 Domain0

Le Domain0 fournit les services de bas niveau aux domaines : disques, entrées et affichage virtuels.

![Figure 3 — Architecture du Domain0](images/figure-3-architecture-du-domain0.png)

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

| Service | Rôle |
| --- | --- |
| Mosquitto | Composant central de messagerie (courtier MQTT). |
| Safecor MQTT tunnels | Proxy filtrant et relayant les messages entre les sockets des domaines et les sockets Mosquitto. |
| Safecor orchestrator | Composant central de gestion des domaines : création des entrées virtuelles QEMU (clavier, souris, tactile), création des fichiers de configuration XEN, démarrage des domaines. |
| Safecor inputs proxy | Proxy filtrant et relayant les données d'entrée entre les domaines graphiques et les périphériques d’entrée physiques (clavier, souris, tactile). |
| Safecor core controller | Contrôleur central pour les services partagés (supervision, capteurs, etc.). |
| Xorg | Gestionnaire de fenêtres assurant l'affichage : il montre le contenu du domaine graphique actif. |
| QEMU | Backend XEN fournissant les périphériques virtuels (disques, partages 9p, PCI et GPU virtuels, etc.). |
| XEN backend | Mécanisme XEN embarqué (blkfront/blkback) gérant certains disques virtuels (CD-ROM, image disque). |

Chaque domaine démarre avec les périphériques suivants :

- un CD-ROM d'amorçage contenant l'image Alpine Linux « vanilla » ;
- un CD-ROM de configuration contenant un fichier « apkovl » définissant la configuration du domaine (nom d'hôte, paquets à installer, etc.) ;
- un partage 9p vers le dépôt Alpine local ;
- un partage 9p vers le stockage local (voir §5.6) ;
- un port série virtuel (pv channel) utilisé pour la messagerie.

S’il s’agit d’un domaine graphique, s'y ajoutent un clavier, une souris et un écran tactile virtuels.

Le Domain0 héberge le paquet « safecor-core », qui contient l'ensemble de la logique de démarrage du système et d'orchestration de la création/destruction des domaines (voir §5.7 pour le détail des scripts).

## 5.3 sys-usb

Le domaine pilote « sys-usb » est un DomU dédié à l'interface USB. C'est l'élément clé de la sécurité vis-à-vis des menaces provenant des périphériques USB (voir §4.2). Il héberge le paquet « safecor-sys-usb » et fournit, via un canal de données dédié, les fonctions suivantes :

- saisie clavier ;
- position de la souris et état des boutons ;
- position tactile ;
- lecture du catalogue de fichiers d'un périphérique USB ;
- lecture d'un fichier depuis un périphérique USB ;
- écriture d'un fichier vers un périphérique USB ;

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

- montage d'un fichier image de stockage virtuel (ISO, vmdk, etc.).

## 5.4 sys-net

Ce domaine, dédié à la capture des interfaces réseau, n'est pas disponible dans la version actuelle du socle (voir §14 « Limites et travaux en cours »).

## 5.5 Domaines utilisateurs (DomU)

Tous les composants métier d'un produit sont déployés dans des domaines utilisateurs. Un domaine utilisateur est une machine virtuelle simple, créée au démarrage du système ; ses paquets sont installés en mémoire et l'ensemble du domaine est détruit à l'arrêt du système ou à la demande.

Dans un domaine, le point de montage racine « / » est un « tmpfs » (disque en mémoire vive RAM) : tous les fichiers qu'il contient disparaissent à la destruction du domaine.

Des disques virtuels additionnels peuvent être attachés selon la configuration définie dans la topologie (voir §8) :

- un disque de « swap », créé dans le Domain0 juste avant le démarrage du domaine et détruit automatiquement à la destruction de celui-ci ;
- un disque temporaire, monté sur « /tmp », permettant d'allouer de l'espace disque temporaire pour les applications en ayant besoin, sans saturer la mémoire du domaine.

Sont également attachés et montés automatiquement :

- le stockage local (voir §5.6), monté sur « /mnt/storage » ;
- le dépôt Alpine local (voir §5.7), monté sur « /mnt/packages ».

## 5.6 Stockage local partagé

Le stockage local est un partage utilisable par les domaines pour stocker des fichiers accessibles aux autres domaines, notamment lorsque les données produites sont trop volumineuses pour la mémoire allouée au domaine, ou lorsque des domaines doivent échanger des fichiers (il n'existe actuellement pas de connexion directe entre domaines à cette fin ; une liaison directe configurable dans la topologie est envisagée).

Ce stockage est un fichier image créé lors du démarrage du système et détruit à son arrêt. Le fichier est chiffré au moyen d'une clé de chiffrement éphémère forte, générée aléatoirement au démarrage. Cette clé n'est jamais écrite sur le disque ni conservée en mémoire au-delà de son usage immédiat. Une fois le fichier image créé et le dispositif de chiffrement initialisé, le disque est monté dans le Domain0 et son point de montage est partagé avec les autres domaines.

Le chiffrement repose sur cryptsetup (LUKS) et une clé AES-512 XTS éphémère générée aléatoirement à chaque démarrage. Le fichier image est détruit à l'arrêt du système ; s'il venait à subsister sur le disque, il serait détruit au démarrage suivant. Même extrait du système, ce fichier ne pourrait pas être déchiffré, la clé aléatoire ayant été perdue dès la fin de l'opération de chiffrement et n'ayant jamais été persistée.

## 5.7 Dépôt Alpine local et traçabilité des paquets

Lors du provisionnement du système, le stockage local est créé sous « /usr/lib/safecor/packages » et contient l'ensemble des paquets du produit et de leurs dépendances (paquets Alpine uniquement). Une fois tous les paquets téléchargés dans le dépôt, celui-ci est signé avec une clé locale, propre à chaque 

::: {custom-style="DatPageBreak"}
PAGEBREAK
:::

installation.

Le dépôt officiel Alpine Linux fournit des paquets signés cryptographiquement, dont la signature est vérifiée avant toute installation à l'aide d'une clé publique embarquée dans le système. Les paquets du produit sont signés par leur propre mainteneur, responsable de la traçabilité en fournissant la clé publique de vérification.

Lors du provisionnement, un dépôt local est créé avec l'ensemble des paquets nécessaires à la création des domaines. Ce dépôt est signé avec une paire de clés éphémère générée aléatoirement lors du provisionnement ; la clé privée est supprimée à l'issue du processus. La clé publique est embarquée dans la configuration de chaque domaine (fichier apkovl du CD-ROM virtuel de configuration). Au démarrage, chaque domaine vérifie la signature de tous les paquets à l'aide de cette clé publique.

## 5.8 Affichage et interface graphique

Le produit peut afficher son propre contenu en déclarant, dans la topologie, un domaine avec l'attribut « has_gui=1 ». Depuis la version 3.1 du socle, plusieurs domaines graphiques peuvent coexister et être commutés via un simple message (voir §8). Un seul domaine graphique est actif à la fois (il possède le « focus »).

Le contrôleur central (« Safecor core controller ») gère les différents affichages afin qu'un seul soit visible en plein écran dans la fenêtre GTK créée par QEMU sur XOrg. Un domaine graphique doit installer le paquet « safecor-gui-base » pour disposer d'un affichage pleinement fonctionnel avec un pilote de carte graphique Cirrus VGA ; à défaut, l'affichage se limite au framebuffer Linux.

## 5.9 Synthèse des machines virtuelles

| Nom | Description | Niveau de confiance |
| --- | --- | --- |
| Dom0 | Domaine 0, machine virtuelle spéciale chargée de la gestion des domaines utilisateurs et de l'interfaçage avec le XenBus. | Élevé |
| sys-usb | Domaine responsable de la gestion des périphériques USB (clavier, souris, périphériques de stockage) et de leur isolation vis-à-vis du reste du système. | Faible |
| sys-net | Domaine destiné à la capture des interfaces réseau — non disponible dans la version actuelle. | Faible (prévu) |
| Domaines métier (DomU) | Domaines hébergeant les composants applicatifs du produit (voir §6 pour SAPHIR). | Variable, selon la nature des données manipulées |
